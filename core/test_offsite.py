"""The off-site backup, the failure alerts and the daily check. rclone is FAKED here: a small Python script plays rclone and keeps its
"remote" in a temporary folder, so no test ever uploads anything or needs rclone installed."""
import gzip
import json
import os
import sys
import tarfile
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from core import backup_alerts, backup_crypto, offsite
from core.management.commands import check_backups
from core.test_ops import make_store, make_user

PASSPHRASE = "a-test-passphrase-that-is-long-enough"
FAKE_RCLONE = r'''
import json, os, sys

root = os.environ["FAKE_REMOTE_DIR"]
args = sys.argv[1:]
with open(os.path.join(root, "calls.log"), "a", encoding="utf-8") as log:
    log.write(args[0] + " " + " ".join(a for a in args[1:] if not a.startswith("--")) + "\n")
if os.environ.get("FAKE_RCLONE_FAIL"):
    sys.stderr.write(os.environ["FAKE_RCLONE_FAIL"] + "\n")
    sys.exit(1)

def where(remote_path):
    return os.path.join(root, "remote", remote_path.split(":", 1)[1])

command = args[0]
rest = [a for a in args[1:] if not a.startswith("--")]
if command == "copyto":
    source, target = rest
    target = where(target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    data = open(source, "rb").read()
    if os.path.exists(target) and "--immutable" in args:
        sys.stderr.write("immutable: file exists\n")
        sys.exit(1)
    if os.environ.get("FAKE_RCLONE_SHORT"):
        data = data[: len(data) // 2]  # the remote ends up with half the file
    if os.environ.get("FAKE_RCLONE_LOSE"):
        data = None  # the upload "works" but the file never shows up
    if data is not None:
        open(target, "wb").write(data)
elif command == "lsjson":
    folder = where(rest[0])
    entries = [{"Name": n, "Size": os.path.getsize(os.path.join(folder, n)), "IsDir": False} for n in sorted(os.listdir(folder))] if os.path.isdir(folder) else []
    print(json.dumps(entries))
elif command == "lsf":
    folder = where(rest[0])
    if not os.path.isdir(folder):
        sys.stderr.write("directory not found\n")
        sys.exit(3)
    for n in sorted(os.listdir(folder)):
        print(n + "/")
else:
    sys.stderr.write("unexpected rclone command: " + command + "\n")
    sys.exit(2)
'''


class FakeRcloneCase(TestCase):
    """Base: a backups folder, a media folder, a fake rclone and its fake remote, all in temporary folders."""

    def setUp(self):
        make_store()
        self.dir = tempfile.mkdtemp()
        self.media = tempfile.mkdtemp()
        self.remote_dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.remote_dir, "remote"))
        script = Path(tempfile.mkdtemp(), "fake_rclone.py")
        script.write_text(FAKE_RCLONE, encoding="utf-8")
        self.settings_override = override_settings(
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ADMINS=[("Developer", "dev@example.com")],
            BACKUP_PASSPHRASE=PASSPHRASE, BACKUP_DIR=self.dir, MEDIA_ROOT=self.media, OFFSITE_REMOTE="fake:",
            OFFSITE_RCLONE=[sys.executable, str(script)], OFFSITE_TIMEOUT_SECONDS=60, OFFSITE_MAX_FILE_MB=200)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        environment = mock.patch.dict(os.environ, {"FAKE_REMOTE_DIR": self.remote_dir})
        environment.start()
        self.addCleanup(environment.stop)

    def make_backup(self, days_ago=0, suffix="0200"):
        call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        newest = sorted(os.listdir(self.dir))[-1]
        if days_ago:  # pretend it was made earlier: rename it, the file name carries the date
            stamp = f"backup-{timezone.localdate() - timedelta(days=days_ago):%Y-%m-%d}-{suffix}.json.gz"
            os.rename(os.path.join(self.dir, newest), os.path.join(self.dir, stamp))
            newest = stamp
        mail.outbox.clear()
        return newest

    def add_photo(self, name="a.jpg", content=b"photo bytes"):
        folder = os.path.join(self.media, "profile_photos")
        os.makedirs(folder, exist_ok=True)
        Path(folder, name).write_bytes(content)

    def remote_files(self):
        found = []
        base = os.path.join(self.remote_dir, "remote")
        for root, _dirs, files in os.walk(base):
            found += [os.path.relpath(os.path.join(root, f), base).replace(os.sep, "/") for f in files]
        return sorted(found)

    def calls(self):
        log = Path(self.remote_dir, "calls.log")
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def run_offsite(self, *args):
        out = StringIO()
        call_command("offsite_backup", *args, stdout=out, stderr=StringIO())
        return out.getvalue()


class OffsiteBackupTests(FakeRcloneCase):
    def test_it_uploads_the_encrypted_database_and_media_from_the_same_run_into_one_folder(self):
        name = self.make_backup()
        self.add_photo()
        message = self.run_offsite()
        files = self.remote_files()
        self.assertEqual(len(files), 2, files)
        folder = files[0].rsplit("/", 1)[0]
        self.assertRegex(folder, r"^daily/\d{4}-\d{2}-\d{2}-\d{4}$")
        self.assertEqual({f.rsplit("/", 1)[0] for f in files}, {folder})  # both files in ONE run folder
        self.assertIn(f"{folder}/{name}.enc", files)
        self.assertTrue(any(f.startswith(f"{folder}/media-") and f.endswith(".tar.gz.enc") for f in files))
        self.assertIn("Off-site copy done", message)

    def test_what_is_uploaded_is_encrypted_with_the_backup_passphrase_and_opens_to_the_real_files(self):
        name = self.make_backup()
        self.add_photo(content=b"my photo")
        self.run_offsite()
        remote = Path(self.remote_dir, "remote")
        db_file = next(remote.rglob("backup-*.enc"))
        media_file = next(remote.rglob("media-*.enc"))
        for encrypted in (db_file, media_file):
            self.assertTrue(backup_crypto.is_encrypted(encrypted.read_bytes()))  # never plain text
            with self.assertRaises(backup_crypto.BackupCryptoError):
                backup_crypto.decrypt_bytes(encrypted.read_bytes(), "not the right passphrase at all")
        self.assertEqual(backup_crypto.decrypt_bytes(db_file.read_bytes(), PASSPHRASE), Path(self.dir, name).read_bytes())
        archive = Path(tempfile.mkdtemp(), "media.tar.gz")
        archive.write_bytes(backup_crypto.decrypt_bytes(media_file.read_bytes(), PASSPHRASE))
        with tarfile.open(archive) as tar:
            self.assertIn("media/profile_photos/a.jpg", tar.getnames())
            self.assertEqual(tar.extractfile("media/profile_photos/a.jpg").read(), b"my photo")

    def test_the_decrypt_command_opens_the_uploaded_files_for_the_restore_drill(self):
        self.make_backup()
        self.add_photo(content=b"drill photo")
        self.run_offsite()
        media_file = next(Path(self.remote_dir, "remote").rglob("media-*.enc"))
        target = os.path.join(tempfile.mkdtemp(), "media.tar.gz")
        call_command("decrypt_backup", str(media_file), "--out", target, stdout=StringIO())
        with tarfile.open(target) as tar:
            self.assertEqual(tar.extractfile("media/profile_photos/a.jpg").read(), b"drill photo")
        with self.assertRaises(CommandError) as caught:  # nothing is overwritten
            call_command("decrypt_backup", str(media_file), "--out", target, stdout=StringIO())
        self.assertIn("already exists", str(caught.exception))
        with override_settings(BACKUP_PASSPHRASE="another-long-passphrase-for-this-test"):
            with self.assertRaises(CommandError) as caught:
                call_command("decrypt_backup", str(media_file), "--out", target + ".2", stdout=StringIO())
        self.assertIn("passphrase is wrong", str(caught.exception))
        self.assertFalse(os.path.exists(target + ".2"))

    def test_only_the_newest_backup_is_uploaded(self):
        self.make_backup(days_ago=3)
        self.make_backup()
        newest = sorted(os.listdir(self.dir))[-1]
        self.run_offsite()
        uploaded = [f for f in self.remote_files() if f.rsplit("/", 1)[1].startswith("backup-")]
        self.assertEqual(len(uploaded), 1)
        self.assertTrue(uploaded[0].endswith(f"/{newest}.enc"))

    def test_it_never_deletes_or_syncs_it_only_uploads_and_looks(self):
        self.make_backup()
        self.add_photo()
        self.run_offsite()
        self.assertTrue({call.split(" ")[0] for call in self.calls()} <= {"copyto", "lsjson"}, self.calls())
        for forbidden in ("delete", "deletefile", "purge", "sync", "move", "moveto", "cleanup", "rmdir", "rmdirs"):
            self.assertNotIn(forbidden, {call.split(" ")[0] for call in self.calls()})
        with self.assertRaises(offsite.OffsiteError):  # and the wrapper itself refuses any other command
            offsite.run_rclone(["delete", "fake:daily"])
        with self.assertRaises(offsite.OffsiteError):
            offsite.run_rclone(["sync", "a", "fake:daily"])

    def test_an_empty_remote_setting_does_nothing_and_says_so(self):
        self.make_backup()
        with override_settings(OFFSITE_REMOTE=""):
            message = self.run_offsite()
        self.assertIn("OFFSITE_REMOTE is empty", message)
        self.assertEqual(self.remote_files(), [])
        self.assertEqual(self.calls(), [])
        self.assertEqual(mail.outbox, [])  # switched off is not a failure: no alert

    def test_without_photos_only_the_database_copy_is_uploaded(self):
        self.make_backup()
        message = self.run_offsite()
        self.assertEqual(len(self.remote_files()), 1)
        self.assertIn("no files", message)

    def test_on_the_first_of_the_month_a_monthly_copy_is_made_too(self):
        self.make_backup()
        first = timezone.make_aware(timezone.datetime(2027, 3, 1, 2, 30))
        with mock.patch("core.management.commands.offsite_backup.timezone.localtime", return_value=first):
            self.run_offsite()
        self.assertEqual(sorted({f.split("/")[0] for f in self.remote_files()}), ["daily", "monthly"])
        self.assertTrue(all("2027-03-01-0230" in f for f in self.remote_files()))
        self.assertEqual(len(self.remote_files()), 2)  # the database copy, once in daily/ and once in monthly/

    def test_a_missing_backup_a_missing_passphrase_or_an_unreadable_file_uploads_nothing(self):
        with self.assertRaises(CommandError) as caught:
            self.run_offsite()
        self.assertIn("no backup file", str(caught.exception))
        self.make_backup()
        with override_settings(BACKUP_PASSPHRASE=""):
            with self.assertRaises(CommandError) as caught:
                self.run_offsite()
        self.assertIn("never uploaded unencrypted", str(caught.exception))
        Path(self.dir, f"backup-{timezone.localdate():%Y-%m-%d}-2359.json.gz").write_bytes(b"not gzip")
        with self.assertRaises(CommandError) as caught:
            self.run_offsite()
        self.assertIn("cannot be read", str(caught.exception))
        self.assertEqual(self.remote_files(), [])

    def test_a_file_too_big_for_the_memory_of_a_small_server_is_refused(self):
        self.make_backup()
        with override_settings(OFFSITE_MAX_FILE_MB=0):
            with self.assertRaises(CommandError) as caught:
                self.run_offsite()
        self.assertIn("OFFSITE_MAX_FILE_MB", str(caught.exception))
        self.assertEqual(self.remote_files(), [])

    def test_no_plain_text_copy_is_left_in_the_temporary_folder(self):
        self.make_backup()
        self.add_photo()
        made = []
        real = tempfile.mkdtemp
        with mock.patch("core.management.commands.offsite_backup.tempfile.mkdtemp", side_effect=lambda **kw: made.append(real(**kw)) or made[-1]):
            self.run_offsite()
        self.assertEqual(len(made), 1)
        self.assertFalse(os.path.exists(made[0]))  # removed after a good run ...
        with mock.patch.dict(os.environ, {"FAKE_RCLONE_FAIL": "boom"}):
            with mock.patch("core.management.commands.offsite_backup.tempfile.mkdtemp", side_effect=lambda **kw: made.append(real(**kw)) or made[-1]):
                with self.assertRaises(CommandError):
                    self.run_offsite()
        self.assertFalse(os.path.exists(made[1]))  # ... and after a failed one

    # ---- checking the remote, and the alert e-mail
    def test_a_file_that_is_not_on_the_remote_after_the_upload_is_a_failure(self):
        self.make_backup()
        with mock.patch.dict(os.environ, {"FAKE_RCLONE_LOSE": "1"}):
            with self.assertRaises(CommandError) as caught:
                self.run_offsite()
        self.assertIn("NOT on the remote", str(caught.exception))

    def test_a_file_with_the_wrong_size_on_the_remote_is_a_failure(self):
        self.make_backup()
        with mock.patch.dict(os.environ, {"FAKE_RCLONE_SHORT": "1"}):
            with self.assertRaises(CommandError) as caught:
                self.run_offsite()
        self.assertIn("its size is", str(caught.exception))

    def test_a_failed_upload_e_mails_backup_failed_with_the_reason_to_admins_and_the_owner(self):
        self.make_backup()
        with mock.patch.dict(os.environ, {"FAKE_RCLONE_FAIL": "couldn't connect to the bucket"}):
            with self.assertRaises(CommandError):
                self.run_offsite()
        (alert,) = mail.outbox
        self.assertEqual(alert.subject, "Backup failed")
        self.assertTrue(alert.body.startswith("Backup failed: The off-site copy FAILED: rclone copyto failed"))
        self.assertIn("couldn't connect to the bucket", alert.body)
        self.assertEqual(sorted(alert.to), ["dev@example.com", "owner@example.com"])
        self.assertNotIn(PASSPHRASE, alert.body)

    def test_rclone_not_installed_is_a_clear_failure_and_an_alert(self):
        self.make_backup()
        with override_settings(OFFSITE_RCLONE=["definitely-not-rclone-xyz"]):
            with self.assertRaises(CommandError) as caught:
                self.run_offsite()
        self.assertIn("rclone is not installed", str(caught.exception))
        self.assertEqual(len(mail.outbox), 1)

    def test_an_rclone_that_hangs_is_stopped(self):
        self.make_backup()
        with mock.patch("core.offsite.subprocess.run", side_effect=__import__("subprocess").TimeoutExpired("rclone", 60)):
            with self.assertRaises(CommandError) as caught:
                self.run_offsite()
        self.assertIn("took longer than", str(caught.exception))


class FailureAlertTests(FakeRcloneCase):
    def test_a_failed_nightly_backup_is_e_mailed(self):
        with mock.patch("core.management.commands.backup_db.write_backup", side_effect=OSError("disk full")):
            with self.assertRaises(CommandError):
                call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        (alert,) = mail.outbox
        self.assertEqual(alert.subject, "Backup failed")
        self.assertIn("Backup failed: The backup FAILED: disk full", alert.body)
        self.assertIn("backup_db", alert.body)

    def test_a_failed_weekly_e_mail_is_reported_even_when_the_mail_server_is_what_failed(self):
        self.make_backup()
        with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("SMTP down")):
            with self.assertLogs("core.backup", level="ERROR") as logged:  # the failed alert is written to the log
                with self.assertRaises(CommandError) as caught:  # it cannot be sent either, and that must not hide the real error
                    call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        self.assertIn("could NOT be emailed", str(caught.exception))
        self.assertIn("Backup alert could not be e-mailed", logged.output[0])

    def test_a_failed_weekly_e_mail_is_e_mailed_to_admins_and_owner(self):
        self.make_backup()
        with override_settings(BACKUP_PASSPHRASE=""):
            with self.assertRaises(CommandError):
                call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        (alert,) = mail.outbox
        self.assertEqual(alert.subject, "Backup failed")
        self.assertEqual(sorted(alert.to), ["dev@example.com", "owner@example.com"])

    def test_an_address_is_only_e_mailed_once_and_an_inactive_owner_is_left_out(self):
        make_user("gone", User.Role.OWNER, is_active=False)
        make_user("second", User.Role.OWNER)
        User.objects.filter(username="second").update(email="DEV@example.com")  # the same address as ADMINS, other letters
        with mock.patch("core.management.commands.backup_db.write_backup", side_effect=OSError("disk full")):
            with self.assertRaises(CommandError):
                call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        self.assertEqual(sorted(a.lower() for a in mail.outbox[0].to), ["dev@example.com", "owner@example.com"])

    def test_an_unexpected_error_is_named_in_the_alert(self):
        with mock.patch("core.management.commands.backup_db.write_backup", side_effect=KeyError("surprise")):
            with self.assertRaises(CommandError):
                call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        self.assertIn("Backup failed:", mail.outbox[0].body)

    def test_a_good_backup_sends_no_alert(self):
        call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        self.assertEqual(mail.outbox, [])

    @override_settings(ADMINS=[])
    def test_with_nobody_to_tell_the_command_still_fails_normally(self):
        User.objects.all().update(is_active=False)  # no active Owner left
        with mock.patch("core.management.commands.backup_db.write_backup", side_effect=OSError("disk full")):
            with self.assertRaises(CommandError):
                call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        self.assertEqual(mail.outbox, [])

    def test_when_the_database_is_down_the_admins_still_get_the_alert_and_the_problem_is_logged(self):
        down = OperationalError("connection refused")
        with mock.patch("core.management.commands.backup_db.write_backup", side_effect=OSError("pg_dump failed")):
            with mock.patch.object(User.objects, "filter", side_effect=down):  # reading the Owners fails
                with self.assertLogs("core.backup", level="ERROR") as logged:
                    with self.assertRaises(CommandError) as caught:
                        call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        self.assertIn("pg_dump failed", str(caught.exception))  # the real error is not hidden
        (alert,) = mail.outbox
        self.assertEqual(alert.subject, "Backup failed")
        self.assertEqual(alert.to, ["dev@example.com"])  # ADMINS only, the Owner could not be read
        self.assertIn("pg_dump failed", alert.body)
        self.assertIn("Could not read the Owner emails", logged.output[0])

    @override_settings(ADMINS=[])
    def test_database_down_and_no_admins_means_no_mail_but_no_crash(self):
        with mock.patch.object(User.objects, "filter", side_effect=OperationalError("connection refused")):
            with self.assertLogs("core.backup", level="ERROR"):
                self.assertFalse(backup_alerts.send_alert("Backup failed", "Backup failed: test"))
        self.assertEqual(mail.outbox, [])


class BigBackupEmailTests(FakeRcloneCase):
    def test_a_backup_too_big_to_attach_says_loudly_that_the_off_site_copy_is_the_main_one(self):
        self.make_backup()
        err = StringIO()
        with mock.patch("core.management.commands.email_backup.MAX_EMAIL_BYTES", 10):
            call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=err)
        (email,) = mail.outbox
        self.assertEqual(email.attachments, [])
        self.assertIn("NO ATTACHMENT", email.subject)
        self.assertIn("THE OFF-SITE COPY IS THE MAIN BACKUP", email.subject)
        self.assertTrue(email.body.startswith("!!! THIS BACKUP IS "))  # first thing the reader sees
        self.assertIn("THE OFF-SITE COPY", email.body.splitlines()[1])
        self.assertIn("too big to attach", email.body)
        self.assertIn("OFF-SITE COPY IS THE MAIN BACKUP", err.getvalue())

    def test_a_normal_backup_e_mail_has_no_such_warning(self):
        self.make_backup()
        call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        (email,) = mail.outbox
        self.assertNotIn("NO ATTACHMENT", email.subject)
        self.assertNotIn("MAIN BACKUP", email.body)


class CheckBackupsTests(FakeRcloneCase):
    def run_check(self, ram=2000, disk=10.0, *args):
        out, err = StringIO(), StringIO()
        with mock.patch.object(check_backups, "free_ram_mb", return_value=ram), \
                mock.patch.object(check_backups, "disk_used_percent", return_value=disk):
            call_command("check_backups", *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def good_state(self):
        self.make_backup()
        self.run_offsite()
        mail.outbox.clear()

    def test_everything_fine_sends_nothing(self):
        self.good_state()
        out, err = self.run_check()
        self.assertEqual(mail.outbox, [])
        self.assertIn("look fine", out)
        self.assertEqual(err, "")

    def test_a_local_backup_older_than_two_days_is_a_warning_two_days_is_not(self):
        self.good_state()
        os.rename(os.path.join(self.dir, sorted(os.listdir(self.dir))[-1]),
                  os.path.join(self.dir, f"backup-{timezone.localdate() - timedelta(days=2):%Y-%m-%d}-0200.json.gz"))
        self.run_check()
        self.assertEqual(mail.outbox, [])
        os.rename(os.path.join(self.dir, sorted(os.listdir(self.dir))[-1]),
                  os.path.join(self.dir, f"backup-{timezone.localdate() - timedelta(days=3):%Y-%m-%d}-0200.json.gz"))
        self.run_check()
        (warning,) = mail.outbox
        self.assertEqual(warning.subject, "Backup warning")
        self.assertIn("newest local backup", warning.body)
        self.assertIn("3 days old", warning.body)
        self.assertEqual(sorted(warning.to), ["dev@example.com", "owner@example.com"])

    def test_no_local_backup_at_all_is_a_warning(self):
        self.run_check()
        self.assertIn("no local backup file", mail.outbox[0].body)

    def test_an_old_or_missing_off_site_copy_is_a_warning(self):
        self.make_backup()  # a good local backup but nothing uploaded yet
        self.run_check()
        self.assertIn("no off-site copy yet", mail.outbox[0].body)
        mail.outbox.clear()
        old = os.path.join(self.remote_dir, "remote", "daily", f"{timezone.localdate() - timedelta(days=5):%Y-%m-%d}-0230")
        os.makedirs(old)
        self.run_check()
        self.assertIn("newest off-site copy is 5 days old", mail.outbox[0].body)
        mail.outbox.clear()
        os.makedirs(os.path.join(self.remote_dir, "remote", "daily", f"{timezone.localdate():%Y-%m-%d}-0230"))
        self.run_check()
        self.assertEqual(mail.outbox, [])  # a fresh run folder is there now

    def test_an_unreachable_remote_is_a_warning_not_a_crash(self):
        self.make_backup()
        with mock.patch.dict(os.environ, {"FAKE_RCLONE_FAIL": "401 unauthorized"}):
            self.run_check()
        self.assertIn("could not be checked", mail.outbox[0].body)
        self.assertIn("401 unauthorized", mail.outbox[0].body)

    def test_without_an_off_site_remote_that_check_is_skipped_and_said_so(self):
        self.make_backup()
        with override_settings(OFFSITE_REMOTE=""):
            out, _ = self.run_check()
        self.assertIn("Off-site check skipped", out)
        self.assertEqual(mail.outbox, [])

    def test_a_disk_over_80_percent_is_a_warning_80_is_not(self):
        self.good_state()
        self.run_check(disk=80.0)
        self.assertEqual(mail.outbox, [])
        self.run_check(disk=80.5)
        self.assertIn("The disk is", mail.outbox[0].body)
        self.assertIn("the limit is 80%", mail.outbox[0].body)

    def test_very_little_free_ram_is_a_warning(self):
        self.good_state()
        self.run_check(ram=100)
        self.assertEqual(mail.outbox, [])
        self.run_check(ram=60)
        self.assertIn("Only 60 MB of RAM", mail.outbox[0].body)

    def test_all_problems_come_in_one_e_mail(self):
        out, err = self.run_check(ram=10, disk=95.0)
        (warning,) = mail.outbox
        self.assertGreaterEqual(warning.body.count("\n- "), 4)  # local, off-site, disk, RAM
        self.assertIn("warning(s) e-mailed", out)

    def test_if_the_warning_cannot_be_sent_the_command_fails(self):
        self.good_state()
        User.objects.all().update(is_active=False)  # no active Owner left
        with override_settings(ADMINS=[]):
            with self.assertRaises(CommandError) as caught:
                self.run_check(disk=99.0)
        self.assertIn("could NOT be sent", str(caught.exception))

    def test_it_changes_nothing(self):
        self.good_state()
        before = (sorted(os.listdir(self.dir)), self.remote_files())
        self.run_check(disk=99.0)
        self.assertEqual((sorted(os.listdir(self.dir)), self.remote_files()), before)

    def test_free_ram_is_read_from_proc_meminfo_where_there_is_one(self):
        text = "MemTotal:        1000000 kB\nMemFree:          1000 kB\nMemAvailable:     204800 kB\n"
        with mock.patch("builtins.open", mock.mock_open(read_data=text)):
            self.assertEqual(check_backups.free_ram_mb(), 200)
        with mock.patch("builtins.open", side_effect=FileNotFoundError):
            self.assertIsNone(check_backups.free_ram_mb())

    def test_the_disk_percentage_is_like_df(self):
        usage = mock.Mock(used=80, free=20, total=100)
        with mock.patch("core.management.commands.check_backups.shutil.disk_usage", return_value=usage):
            self.assertAlmostEqual(check_backups.disk_used_percent(self.dir), 80.0)
        # a folder that does not exist yet is measured through the nearest folder that does
        with mock.patch("core.management.commands.check_backups.shutil.disk_usage", return_value=usage):
            self.assertAlmostEqual(check_backups.disk_used_percent(os.path.join(self.dir, "not", "yet")), 80.0)


class OffsiteSettingsTests(TestCase):
    def test_the_defaults_are_off_and_safe_and_the_env_example_documents_them(self):
        from django.conf import settings
        text = Path(settings.BASE_DIR, "config/settings.py").read_text(encoding="utf-8")
        for line in ('OFFSITE_REMOTE = env("OFFSITE_REMOTE", default="")', 'OFFSITE_RCLONE = env("OFFSITE_RCLONE", default="rclone")',
                     'CHECK_MAX_DISK_PERCENT = env.int("CHECK_MAX_DISK_PERCENT", default=80)'):
            self.assertIn(line, text)
        example = Path(settings.BASE_DIR, ".env.example").read_text(encoding="utf-8")
        for name in ("OFFSITE_REMOTE", "OFFSITE_MAX_FILE_MB", "CHECK_MAX_DISK_PERCENT", "CHECK_MIN_FREE_RAM_MB"):
            self.assertIn(f"# {name}=", example)
        self.assertNotRegex(example, r"(?m)^OFFSITE_REMOTE=\S")  # no real remote in the example

    def test_the_remote_prefix_works_for_a_crypt_remote_and_a_bucket_path(self):
        with override_settings(OFFSITE_REMOTE="b2crypt:"):
            self.assertEqual(offsite.remote_base(), "b2crypt:")
        with override_settings(OFFSITE_REMOTE="b2:my-bucket/"):
            self.assertEqual(offsite.remote_base(), "b2:my-bucket/")
        with override_settings(OFFSITE_REMOTE="b2:my-bucket"):
            self.assertEqual(offsite.remote_base(), "b2:my-bucket/")

    def test_an_rclone_setting_given_as_text_is_split_like_a_shell_would(self):
        with override_settings(OFFSITE_RCLONE="/usr/bin/rclone --config /home/appuser/.config/rclone/rclone.conf"):
            self.assertEqual(offsite.rclone_program(), ["/usr/bin/rclone", "--config", "/home/appuser/.config/rclone/rclone.conf"])
