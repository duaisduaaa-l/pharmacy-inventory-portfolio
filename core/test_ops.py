"""Tests for running the app for real: backups and restore, logging, deployment checks, security headers, static files."""
import gzip
import json
import logging
import os
import subprocess
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing import services as billing
from billing.models import Bill, BillNumberCounter
from core import backup_crypto
from core.activity import log_activity
from core.models import ActivityLog, StoreSettings
from inventory.models import Batch, Dealer, Medicine


def make_user(username, role, **extra):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role, **extra)


def make_store():
    """A small store with users, stock, a bill and some activity."""
    owner = make_user("owner", User.Role.OWNER)
    staff = make_user("staff1", User.Role.RECEPTIONIST)
    s = StoreSettings.load()
    s.store_name, s.theme = "Demo Store", "navy"
    s.save()
    dealer = Dealer.objects.create(name="Sharma Agency")
    arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"), default_dealer=dealer)
    Batch.objects.create(medicine=arnica, batch_no="A1", qty_left=100, buy_price=Decimal("20"),
                         expiry=timezone.localdate() + timedelta(days=400), dealer=dealer)
    billing.create_bills(staff, {"patient": "Ravi", "age": None, "address": "", "phone": "",
                                 "items": [{"medId": arnica, "qty": 3, "price": None}]})
    log_activity(owner, "Logged in", "Logged in")
    return owner, staff


def snapshot():
    """Everything that matters, as plain data, to compare before a backup and after a restore."""
    return {
        "users": sorted(User.objects.values_list("username", "password", "role", "email", "is_active")),
        "dealers": sorted(Dealer.objects.values_list("name", flat=True)),
        "medicines": sorted(Medicine.objects.values_list("name", "company", "price")),
        "batches": sorted(Batch.objects.values_list("batch_no", "qty_left", "expiry")),
        "bills": sorted(Bill.objects.values_list("number", "patient_name", "total", "status")),
        "counters": dict(BillNumberCounter.objects.values_list("system", "last_number")),  # one counter per store
        "store": StoreSettings.load().store_name,
        "log": sorted(ActivityLog.objects.values_list("action", "detail", "user_name")),
    }


class BackupTests(TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        make_store()

    def run_backup(self, *args):
        out = StringIO()
        call_command("backup_db", "--dir", self.dir, *args, stdout=out)
        return out.getvalue()

    def files(self):
        return sorted(os.listdir(self.dir))

    def test_backup_file_is_dated_readable_and_complete(self):
        message = self.run_backup()
        (name,) = self.files()
        self.assertRegex(name, r"^backup-\d{4}-\d{2}-\d{2}-\d{4}\.json\.gz$")
        self.assertIn("Backup saved", message)
        with gzip.open(os.path.join(self.dir, name), "rt", encoding="utf-8") as f:
            records = json.load(f)
        models_in_backup = {r["model"] for r in records}
        for expected in ("accounts.user", "inventory.medicine", "inventory.batch", "billing.bill", "billing.billnumbercounter",
                         "core.activitylog", "core.storesettings", "auth.group"):
            self.assertIn(expected, models_in_backup)
        for left_out in ("sessions.session", "contenttypes.contenttype", "auth.permission"):
            self.assertNotIn(left_out, models_in_backup)
        self.assertEqual(len([r for r in records if r["model"] == "accounts.user"]), 2)

    def make_old(self, days_ago, suffix="0200"):
        name = f"backup-{timezone.localdate() - timedelta(days=days_ago):%Y-%m-%d}-{suffix}.json.gz"
        Path(self.dir, name).write_bytes(b"x")
        return name

    @override_settings(BACKUP_KEEP_DAYS=14)
    def test_local_copies_older_than_the_setting_are_deleted_newer_ones_and_other_files_stay(self):
        old, just_over, edge, recent = self.make_old(45), self.make_old(15), self.make_old(14), self.make_old(13)
        Path(self.dir, "notes.txt").write_text("keep me")
        Path(self.dir, "backup-old.txt").write_text("keep me too")
        message = self.run_backup()
        left = self.files()
        self.assertNotIn(old, left)
        self.assertNotIn(just_over, left)
        self.assertIn(edge, left)  # exactly 14 days old is not "older than 14 days"
        self.assertIn(recent, left)
        self.assertIn("notes.txt", left)
        self.assertIn("backup-old.txt", left)
        self.assertIn("Old backups removed: 2", message)

    @override_settings(BACKUP_KEEP_DAYS=3)
    def test_the_setting_decides_how_many_days_are_kept(self):
        four, three = self.make_old(4), self.make_old(3)
        self.run_backup()
        self.assertNotIn(four, self.files())
        self.assertIn(three, self.files())

    def test_the_default_is_14_days_and_it_is_documented_in_the_env_example(self):
        settings_text = Path(settings.BASE_DIR, "config/settings.py").read_text(encoding="utf-8")
        self.assertIn('BACKUP_KEEP_DAYS = env.int("BACKUP_KEEP_DAYS", default=14)', settings_text)
        example = Path(settings.BASE_DIR, ".env.example").read_text(encoding="utf-8")
        self.assertIn("# BACKUP_KEEP_DAYS=14", example)

    def test_keep_days_can_be_changed(self):
        name = self.make_old(10)
        self.run_backup("--keep-days", "5")
        self.assertNotIn(name, self.files())

    def test_a_rolling_set_keeps_a_new_file_every_night_and_drops_the_oldest(self):
        # Seven nights in a row, keeping 3 days: the folder never holds more than the last 4 dates (today and 3 back).
        names = [self.make_old(days) for days in range(10, 3, -1)]  # files from 10, 9, ... 4 days ago
        self.run_backup("--keep-days", "3")
        left = self.files()
        for name in names:
            self.assertNotIn(name, left)  # all of them are older than 3 days
        self.assertEqual(len(left), 1)  # only the backup made just now

    def test_a_number_of_days_below_one_is_refused_before_anything_is_written_or_deleted(self):
        old = self.make_old(60)
        for bad in ("0", "-3"):
            with self.assertRaises(CommandError) as caught:
                self.run_backup("--keep-days", bad)
            self.assertIn("at least 1", str(caught.exception))
        self.assertEqual(self.files(), [old])  # no new file, the old one is untouched

    @override_settings(BACKUP_KEEP_DAYS=0)
    def test_a_zero_in_the_env_setting_is_refused_too(self):
        with self.assertRaises(CommandError) as caught:
            self.run_backup()
        self.assertIn("BACKUP_KEEP_DAYS", str(caught.exception))
        self.assertEqual(self.files(), [])

    def test_the_backup_just_made_is_never_deleted_even_when_only_one_day_is_kept(self):
        two_days, yesterday = self.make_old(2), self.make_old(1)
        self.run_backup("--keep-days", "1")
        left = self.files()
        self.assertNotIn(two_days, left)
        self.assertIn(yesterday, left)
        self.assertEqual(len(left), 2)  # yesterday's file and the new one

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", BACKUP_EMAIL_TO=["backup@example.org"])
    def test_backup_db_never_sends_email_only_email_backup_does(self):
        make_user("second", User.Role.OWNER)  # owners with an email exist and an address is set: still nothing is sent
        message = self.run_backup()
        self.assertEqual(mail.outbox, [])
        self.assertIn("Backup saved", message)
        self.assertNotIn("emailed", message)
        self.assertEqual(len(self.files()), 1)

    def test_a_failed_dump_is_an_error(self):
        with mock.patch("core.management.commands.backup_db.write_backup", side_effect=OSError("disk full")):
            with self.assertRaises(CommandError) as caught:
                self.run_backup()
        self.assertIn("The backup FAILED", str(caught.exception))

    def test_a_dump_that_stops_half_way_leaves_no_file_behind(self):
        # A half-written file would sit in the folder looking like a good backup.
        with mock.patch("core.management.commands.backup_db.call_command", side_effect=OSError("disk full")):
            with self.assertRaises(CommandError):
                self.run_backup()
        self.assertEqual(self.files(), [])


TEST_PASSPHRASE = "a-test-passphrase-that-is-long-enough"


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", BACKUP_KEEP_DAYS=14, BACKUP_PASSPHRASE=TEST_PASSPHRASE, ADMINS=[])
class EmailBackupTests(TestCase):
    """The weekly `email_backup` command: it sends the newest file and does nothing else."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        make_store()

    def write_backup_file(self, days_ago, suffix="0200", content=None):
        name = f"backup-{timezone.localdate() - timedelta(days=days_ago):%Y-%m-%d}-{suffix}.json.gz"
        records = content if content is not None else [{"model": "inventory.dealer", "pk": 1, "fields": {"name": "Sample"}}]
        with gzip.open(os.path.join(self.dir, name), "wt", encoding="utf-8") as f:
            json.dump(records, f)
        return name

    def files(self):
        return sorted(os.listdir(self.dir))

    def assert_only_a_failure_alert_was_sent(self):
        """No backup left the server. The only e-mail is the short "Backup failed" alert to the Owner."""
        self.assertEqual([m.subject for m in mail.outbox], ["Backup failed"])
        self.assertTrue(mail.outbox[0].body.startswith("Backup failed: "))
        self.assertEqual(mail.outbox[0].attachments, [])

    def run_email(self, *args):
        out, err = StringIO(), StringIO()
        call_command("email_backup", "--dir", self.dir, *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_only_the_newest_file_is_emailed_to_the_active_owners(self):
        make_user("second", User.Role.OWNER)
        make_user("gone", User.Role.OWNER, is_active=False)
        self.write_backup_file(2)
        self.write_backup_file(1)
        newest = self.write_backup_file(0)
        message, _ = self.run_email()
        (email,) = mail.outbox
        self.assertEqual(sorted(email.to), ["owner@example.com", "second@example.com"])
        (attachment,) = email.attachments
        self.assertEqual(attachment[0], newest + ".enc")  # the attachment is the encrypted file
        self.assertEqual(backup_crypto.decrypt_bytes(attachment[1], TEST_PASSPHRASE), Path(self.dir, newest).read_bytes())
        self.assertIn("Store backup", email.subject)
        self.assertIn("emailed", message)
        self.assertNotIn("WARNING", email.body)

    def test_two_files_from_the_same_day_send_the_later_one(self):
        self.write_backup_file(0, "0200")
        later = self.write_backup_file(0, "2330")
        self.run_email()
        self.assertEqual(mail.outbox[0].attachments[0][0], later + ".enc")

    def test_it_makes_no_backup_and_deletes_nothing_even_very_old_files(self):
        ancient = self.write_backup_file(400)
        self.write_backup_file(0)
        before = self.files()
        self.run_email()
        self.assertEqual(self.files(), before)
        self.assertIn(ancient, self.files())  # only backup_db deletes old files, never the weekly email

    def test_the_email_says_how_long_the_server_keeps_its_own_copies(self):
        self.write_backup_file(0)
        self.run_email()
        self.assertIn("last 14 days", mail.outbox[0].body)

    @override_settings(BACKUP_EMAIL_TO=["backup@example.org"])
    def test_backup_email_to_overrides_the_owners(self):
        self.write_backup_file(0)
        self.run_email()
        self.assertEqual(mail.outbox[0].to, ["backup@example.org"])

    def test_the_backups_folder_setting_is_used_when_no_folder_is_given(self):
        self.write_backup_file(0)
        with override_settings(BACKUP_DIR=self.dir):
            call_command("email_backup", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(len(mail.outbox), 1)

    def test_no_backup_file_is_an_error_and_nothing_is_sent(self):
        with self.assertRaises(CommandError) as caught:
            self.run_email()
        self.assertIn("no backup file", str(caught.exception))
        self.assert_only_a_failure_alert_was_sent()

    def test_a_missing_folder_is_the_same_error(self):
        with self.assertRaises(CommandError) as caught:
            call_command("email_backup", "--dir", os.path.join(self.dir, "nope"), stdout=StringIO(), stderr=StringIO())
        self.assertIn("no backup file", str(caught.exception))
        self.assert_only_a_failure_alert_was_sent()

    def test_files_that_are_not_backups_are_ignored(self):
        Path(self.dir, "notes.txt").write_text("not a backup")
        Path(self.dir, "backup-old.txt").write_text("not a backup either")
        with self.assertRaises(CommandError):
            self.run_email()
        self.assert_only_a_failure_alert_was_sent()

    def test_an_unreadable_newest_file_is_not_emailed(self):
        name = f"backup-{timezone.localdate():%Y-%m-%d}-0300.json.gz"
        Path(self.dir, name).write_bytes(b"this is not gzip")
        self.write_backup_file(1)  # an older good file must NOT be sent in its place without anyone knowing
        with self.assertRaises(CommandError) as caught:
            self.run_email()
        self.assertIn("cannot be read", str(caught.exception))
        self.assert_only_a_failure_alert_was_sent()
        self.assertIn("cannot be read", mail.outbox[0].body)

    def test_no_owner_email_is_an_error(self):
        User.objects.filter(role="owner").update(email="")
        self.write_backup_file(0)
        with self.assertRaises(CommandError) as caught:
            self.run_email()
        self.assertIn("no Owner email found", str(caught.exception))
        self.assertEqual(mail.outbox, [])

    def test_a_mail_server_failure_is_reported_loudly(self):
        self.write_backup_file(0)
        with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("SMTP down")):
            with self.assertRaises(CommandError) as caught:
                self.run_email()
        self.assertIn("could NOT be emailed", str(caught.exception))

    def test_a_file_too_big_for_email_is_not_attached(self):
        self.write_backup_file(0)
        with mock.patch("core.management.commands.email_backup.MAX_EMAIL_BYTES", 10):
            self.run_email()
        self.assertEqual(mail.outbox[0].attachments, [])
        self.assertIn("too big to attach", mail.outbox[0].body)

    def test_a_fresh_backup_gives_no_warning(self):
        self.write_backup_file(1)
        _, err = self.run_email()
        self.assertEqual(err, "")
        self.assertNotIn("WARNING", mail.outbox[0].body)

    def test_an_old_newest_file_is_still_sent_but_with_a_loud_warning(self):
        # If the newest file is 5 days old, the nightly backup has stopped. Say so, in the output and in the email.
        self.write_backup_file(5)
        _, err = self.run_email()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("5 days old", err)
        self.assertIn("WARNING", mail.outbox[0].body)
        self.assertIn("5 days old", mail.outbox[0].body)

    def test_two_days_old_is_still_fine(self):
        self.write_backup_file(2)
        _, err = self.run_email()
        self.assertEqual(err, "")


class RestoreTests(TransactionTestCase):
    """Restore flushes the database, so it needs a TransactionTestCase."""

    def setUp(self):
        cache.clear()
        self.dir = tempfile.mkdtemp()
        make_store()

    def backup(self):
        call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        return os.path.join(self.dir, os.listdir(self.dir)[0])

    def test_restore_brings_back_exactly_what_was_saved(self):
        before = snapshot()
        path = self.backup()
        # Things go wrong after the backup: data is deleted, changed and added.
        Bill.objects.all().delete()
        Dealer.objects.create(name="Added after the backup")
        Medicine.objects.all().update(price=Decimal("1"))
        User.objects.filter(username="staff1").delete()
        StoreSettings.objects.all().delete()
        self.assertNotEqual(snapshot_or_none(), before)

        out = StringIO()
        call_command("restore_db", path, "--yes", stdout=out)
        self.assertIn("Backup restored", out.getvalue())
        self.assertEqual(snapshot(), before)

    def test_after_a_restore_people_can_log_in_and_billing_continues(self):
        path = self.backup()
        call_command("restore_db", path, "--yes", stdout=StringIO())
        client = APIClient()
        self.assertEqual(client.post("/api/auth/login/", {"username": "owner", "password": "Strong#123"}, format="json").status_code, 200)
        self.assertEqual(sorted(User.objects.get(username="staff1").groups.values_list("name", flat=True)), ["Receptionist"])
        medicine = Medicine.objects.get()
        bill = client.post("/api/bills/", {"patient": "After", "items": [{"medId": str(medicine.pk), "qty": 1}]}, format="json")
        self.assertEqual(bill.status_code, 201, bill.data)
        self.assertEqual(bill.data["bill"]["no"], 1002)  # the bill number counter was restored too
        self.assertEqual(client.get("/admin/").status_code, 200)  # the Owner still has admin access after the restore
        self.assertTrue(User.objects.get(username="owner").is_superuser and not User.objects.get(username="staff1").is_staff)

    def test_restore_needs_yes_and_a_real_file(self):
        path = self.backup()
        with self.assertRaises(CommandError) as caught:
            call_command("restore_db", path, stdout=StringIO())
        self.assertIn("--yes", str(caught.exception))
        self.assertEqual(Dealer.objects.count(), 1)  # nothing was touched
        with self.assertRaises(CommandError):
            call_command("restore_db", os.path.join(self.dir, "missing.json.gz"), "--yes", stdout=StringIO())

    def test_a_damaged_or_wrong_file_is_refused_before_anything_is_deleted(self):
        before = snapshot()
        damaged = Path(self.dir, "backup-damaged.json.gz")
        damaged.write_bytes(b"this is not a gzip file")
        empty = Path(self.dir, "backup-empty.json.gz")
        with gzip.open(empty, "wt", encoding="utf-8") as f:
            json.dump([], f)
        other = Path(self.dir, "backup-other.json.gz")
        with gzip.open(other, "wt", encoding="utf-8") as f:
            json.dump({"hello": "world"}, f)
        for path in (damaged, empty, other):
            with self.assertRaises(CommandError) as caught:
                call_command("restore_db", str(path), "--yes", stdout=StringIO())
            self.assertIn("Nothing was changed", str(caught.exception), path.name)
            self.assertEqual(snapshot(), before, path.name)

    def test_if_the_backup_cannot_be_loaded_the_old_data_comes_back(self):
        # The delete and the load are one transaction: a backup that fails half way must not leave an empty store.
        before = snapshot()
        path = self.backup()
        with gzip.open(path, "rt", encoding="utf-8") as f:
            records = json.load(f)
        records.append({"model": "inventory.medicine", "pk": 999, "fields": {"name": "Broken", "company": "X", "price": "not a number"}})
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(records, f)
        with self.assertRaises(CommandError) as caught:
            call_command("restore_db", path, "--yes", stdout=StringIO())
        self.assertIn("left as it was", str(caught.exception))
        self.assertEqual(snapshot(), before)
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "owner", "password": "Strong#123"}, format="json").status_code, 200)


def snapshot_or_none():
    try:
        return snapshot()
    except Exception:
        return None


class LoggingTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []

    def test_log_file_and_error_email_are_set_up(self):
        handlers = settings.LOGGING["loggers"]["django.request"]["handlers"]
        self.assertIn("file", handlers)
        self.assertIn("mail_admins", handlers)
        self.assertTrue(str(settings.LOGGING["handlers"]["file"]["filename"]).endswith(os.path.join("logs", "app.log")))

    @override_settings(ROOT_URLCONF="core.boom_urls", DEBUG=False, ADMINS=[("Owner", "owner@example.com")],
                       EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_a_server_error_is_emailed_to_the_admins_and_written_to_the_log_file(self):
        log_file = Path(settings.LOGGING["handlers"]["file"]["filename"])
        size_before = log_file.stat().st_size if log_file.exists() else 0
        response = Client(raise_request_exception=False).get("/boom/")
        self.assertEqual(response.status_code, 500)
        (email,) = mail.outbox
        self.assertEqual(email.to, ["owner@example.com"])
        self.assertIn("test explosion", email.body)
        for handler in logging.getLogger("django.request").handlers:
            handler.flush()
        with open(log_file, encoding="utf-8") as f:
            f.seek(size_before)
            written = f.read()
        self.assertIn("Internal Server Error: /boom/", written)

    @override_settings(ROOT_URLCONF="core.boom_urls", DEBUG=True, ADMINS=[("Owner", "owner@example.com")],
                       EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_no_error_email_while_developing(self):
        with self.assertLogs("django.request", level="ERROR"):
            Client(raise_request_exception=False).get("/boom/")
        self.assertEqual(mail.outbox, [])

    def test_a_login_lockout_is_logged_without_the_password(self):
        with self.assertLogs("accounts.views", level="WARNING") as logs:
            for _ in range(5):
                APIClient().post("/api/auth/login/", {"username": "ghost", "password": "SuperSecret#1"}, format="json")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("ghost", logs.output[0])
        self.assertNotIn("SuperSecret", logs.output[0])


class DeployCheckTests(TestCase):
    """`python manage.py check --deploy` must pass with no warnings on a properly set up server."""

    def check(self, **env):
        base = {"DEBUG": "False", "SECRET_KEY": "Qx7vLm2Zr9TkBw4HsNe8UcYd3FaJg6PoVi5RtXz1CbMn0KuEyAh-_Sq", "ALLOWED_HOSTS": "inventory.example.com",
                "ADMIN_URL": "manage-7f3k9q/", "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                "EMAIL_HOST": "smtp.example.com", "ADMINS": "Owner:owner@example.com", "BACKUP_PASSPHRASE": "a-test-passphrase-that-is-long-enough",
                "DATABASE_URL": "postgres://store_user:store_password@localhost:5432/store_db"}  # only read, never connected to
        base.update(env)
        return subprocess.run([sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
                              cwd=settings.BASE_DIR, env={**os.environ, **base}, capture_output=True, text=True, timeout=120)

    def test_a_proper_production_setup_has_no_warnings(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no issues", result.stdout + result.stderr)

    def test_sloppy_settings_are_caught(self):
        result = self.check(ADMIN_URL="admin/", EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend", ADMINS="")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        for code in ("core.W001", "core.W002", "core.W003"):
            self.assertIn(code, output)

    def test_debug_on_in_production_is_caught(self):
        self.assertNotEqual(self.check(DEBUG="True").returncode, 0)

    def test_the_app_will_not_start_without_a_secret_key(self):
        result = self.check(SECRET_KEY="")
        self.assertNotEqual(result.returncode, 0)


class SecurityHeaderTests(TestCase):
    def test_pages_carry_a_strict_content_security_policy(self):
        response = self.client.get("/")
        csp = response["Content-Security-Policy"]
        self.assertIn("script-src 'self';", csp)
        self.assertNotIn("unsafe-inline'; style", csp.replace("script-src 'self';", ""))  # scripts never allow inline code
        script_part = csp.split("script-src")[1].split(";")[0]
        self.assertNotIn("unsafe-inline", script_part)
        self.assertNotIn("unsafe-eval", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertIn("camera=()", response["Permissions-Policy"])

    def test_the_page_has_no_inline_script_for_the_policy_to_block(self):
        html = self.client.get("/").content.decode()
        self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>")
        self.assertNotRegex(html, r"\son[a-z]+\s*=")

    def test_api_answers_have_the_headers_too(self):
        self.assertIn("Content-Security-Policy", self.client.get("/api/public/"))

    def test_browsers_asking_for_a_favicon_get_a_quiet_answer_and_the_page_has_its_own_icon(self):
        self.assertEqual(self.client.get("/favicon.ico").status_code, 204)
        self.assertIn('rel="icon"', self.client.get("/").content.decode())

    def test_bill_table_scrolls_inside_the_bill_on_phones(self):
        css = Path(settings.BASE_DIR, "static/css/app.css").read_text(encoding="utf-8")
        self.assertIn(".main{min-width:0}", css)
        self.assertIn(".paper .scroll{overflow-x:auto}", css)

    def test_printed_bill_has_no_page_margin_so_the_browser_cannot_print_its_header_and_footer(self):
        import re

        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        css = Path(settings.BASE_DIR, "static/css/app.css").read_text(encoding="utf-8")
        # Chrome and Edge print the date, page title and web address only inside a page margin. With margin 0 they have
        # no room, even when "Headers and footers" is ticked, so nothing may ever give @page a margin again.
        self.assertIn("@page{size:${PAPERS[p].size};margin:0}", js)
        self.assertEqual(re.findall(r"@page\{.*?margin:([^;}]*)\}", js), ["0"])  # the one @page rule, margin 0
        self.assertEqual(re.findall(r"@page\s*\{", css), [])  # and the stylesheet adds none of its own

    def test_printed_bill_keeps_10mm_free_on_all_four_sides_for_every_paper_size(self):
        import re

        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        css = Path(settings.BASE_DIR, "static/css/app.css").read_text(encoding="utf-8")
        side = int(re.search(r"const PRINT_SIDE_MM=(\d+);", js).group(1))
        self.assertGreaterEqual(side, 8)
        # Left and right: padding on the print root (it does not depend on the print window's Margins box).
        self.assertRegex(css, r"#print-root\{display:block!important;box-sizing:border-box;padding:0 var\(--print-side,10mm\)\}")
        # Top and bottom: empty header and footer rows of a table around the bill. A browser repeats them on every page,
        # so a long bill that runs onto a second page still has free space at the top and bottom of each page.
        self.assertIn(".pr-frame thead{display:table-header-group}.pr-frame tfoot{display:table-footer-group}", css)
        self.assertIn(".pr-gap{height:var(--print-side,10mm)}", css)
        self.assertIn('<table class="pr-frame"><thead><tr><td><div class="pr-gap"></div></td></tr></thead>', js)
        self.assertIn('<tfoot><tr><td><div class="pr-gap"></div></td></tr></tfoot></table>', js)
        # every bill goes in the body of its own table (one table per bill, so a cart that made 2 bills prints 2 pages)
        self.assertIn('r.querySelectorAll(".pr-body").forEach((cell,i)=>{const c=pv[i].cloneNode(true);', js)
        self.assertIn(" .pr-frame + .pr-frame{break-before:page;page-break-before:always}", css)  # each bill after the first starts a new page
        # The bill is scaled to the page width minus both sides, for A2 to A6.
        self.assertIn("(PAPERS[p].w-2*PRINT_SIDE_MM)*3.78", js)
        for name, width in (("A2", 420), ("A3", 297), ("A4", 210), ("A5", 148), ("A6", 105)):
            self.assertIn(f"{name}:{{w:{width},", js)

    def test_the_admin_site_is_left_out_so_its_own_scripts_keep_working(self):
        self.assertNotIn("Content-Security-Policy", self.client.get("/admin/login/"))

    @override_settings(CSP_ENABLED=False)
    def test_the_policy_can_be_switched_off_quickly(self):
        self.assertNotIn("Content-Security-Policy", self.client.get("/"))

    def test_a_profile_photo_cannot_run_anything(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        user = make_user("owner", User.Role.OWNER)
        client = APIClient()
        client.force_login(user)
        buffer = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buffer, "PNG")
        with override_settings(MEDIA_ROOT=tempfile.mkdtemp()):
            client.post("/api/auth/me/photo/", {"photo": SimpleUploadedFile("a.png", buffer.getvalue())}, format="multipart")
            response = client.get(f"/api/users/{user.pk}/photo/")
        self.assertEqual(response["Content-Security-Policy"], "default-src 'none'; sandbox")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")


class FrontEndCodeTests(TestCase):
    """The Content-Security-Policy only allows our own script, so the script must not need anything else."""

    def test_app_js_has_nothing_the_security_policy_would_block(self):
        text = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        for bad in ("eval(", "new Function", "javascript:", "document.write", "cdnjs.cloudflare.com", "unpkg.com"):
            self.assertNotIn(bad, text, bad)
        self.assertNotRegex(text, r"\son[a-z]+\s*=\s*[\"'\\]")  # no onclick="..." style handlers in the HTML it builds

    def test_card_text_is_escaped(self):
        """Regression: the Dealers screen once put a dealer bill number into the page as raw HTML."""
        text = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        self.assertIn('<div class="h">${esc(h)}</div>', text)


class StaticFilesTests(TestCase):
    def test_collectstatic_gathers_the_app_and_admin_files(self):
        target = tempfile.mkdtemp()
        with override_settings(STATIC_ROOT=target):
            call_command("collectstatic", interactive=False, verbosity=0)
        found = {p.relative_to(target).as_posix() for p in Path(target).rglob("*") if p.is_file()}
        self.assertIn("js/app.js", found)
        self.assertIn("css/app.css", found)
        self.assertTrue(any(f.startswith("admin/") for f in found))
