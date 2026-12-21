"""The e-mailed backup is encrypted with a passphrase from .env, and restore_db can open it when given the passphrase."""
import gzip
import os
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core import checks, mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from accounts.models import User
from core import backup_crypto
from core.models import StoreSettings
from core.test_ops import make_store, snapshot
from inventory.models import Dealer

PASSPHRASE = "correct-horse-battery-staple-42"
OTHER = "a-completely-different-passphrase-1"
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


class CryptoTests(SimpleTestCase):
    def test_what_goes_in_comes_out(self):
        data = gzip.compress(b'[{"model": "inventory.dealer", "pk": 1, "fields": {"name": "Sample"}}]')
        locked = backup_crypto.encrypt_bytes(data, PASSPHRASE)
        self.assertEqual(backup_crypto.decrypt_bytes(locked, PASSPHRASE), data)

    def test_the_locked_file_shows_nothing_of_the_data(self):
        data = b"patient names and password hashes " * 200
        locked = backup_crypto.encrypt_bytes(data, PASSPHRASE)
        self.assertTrue(locked.startswith(backup_crypto.MAGIC))
        self.assertNotIn(b"patient names", locked)
        self.assertNotIn(b"\x1f\x8b", locked[:20])  # not a gzip file any more
        self.assertGreater(len(locked), len(data))

    def test_every_file_is_locked_differently_even_with_the_same_passphrase_and_data(self):
        self.assertNotEqual(backup_crypto.encrypt_bytes(b"same", PASSPHRASE), backup_crypto.encrypt_bytes(b"same", PASSPHRASE))

    def test_a_wrong_passphrase_is_refused_with_a_plain_message(self):
        locked = backup_crypto.encrypt_bytes(b"secret", PASSPHRASE)
        for wrong in (OTHER, "", PASSPHRASE + " ", PASSPHRASE.upper()):
            with self.assertRaises(backup_crypto.BackupCryptoError) as caught:
                backup_crypto.decrypt_bytes(locked, wrong)
            self.assertIn("passphrase is wrong, or the file is damaged", str(caught.exception))

    def test_one_changed_byte_anywhere_is_noticed(self):
        locked = bytearray(backup_crypto.encrypt_bytes(b"secret data " * 50, PASSPHRASE))
        for position in (len(backup_crypto.MAGIC) + 3, len(backup_crypto.MAGIC) + backup_crypto.SALT_BYTES + 3, len(locked) // 2, len(locked) - 1):
            damaged = bytearray(locked)
            damaged[position] ^= 0x01
            with self.assertRaises(backup_crypto.BackupCryptoError):
                backup_crypto.decrypt_bytes(bytes(damaged), PASSPHRASE)

    def test_a_cut_off_or_foreign_file_is_refused(self):
        locked = backup_crypto.encrypt_bytes(b"secret", PASSPHRASE)
        for blob in (locked[:20], locked[:-5], b"", b"STOREBK1", gzip.compress(b"[]"), b"just some text"):
            with self.assertRaises(backup_crypto.BackupCryptoError):
                backup_crypto.decrypt_bytes(blob, PASSPHRASE)

    def test_a_short_or_missing_passphrase_cannot_be_used_to_lock_anything(self):
        for bad in ("", "short", "x" * (backup_crypto.MIN_PASSPHRASE_LENGTH - 1)):
            with self.assertRaises(backup_crypto.BackupCryptoError):
                backup_crypto.encrypt_bytes(b"data", bad)
        self.assertIsNone(backup_crypto.passphrase_problem("x" * backup_crypto.MIN_PASSPHRASE_LENGTH))
        self.assertIn("not set", backup_crypto.passphrase_problem(""))
        self.assertIn("too short", backup_crypto.passphrase_problem("short"))

    def test_the_file_is_recognised_by_its_start(self):
        self.assertTrue(backup_crypto.is_encrypted(backup_crypto.encrypt_bytes(b"x", PASSPHRASE)[:8]))
        self.assertFalse(backup_crypto.is_encrypted(gzip.compress(b"[]")[:8]))


@override_settings(EMAIL_BACKEND=LOCMEM, BACKUP_PASSPHRASE=PASSPHRASE)
class WeeklyEmailIsEncryptedTests(TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.owner, self.staff = make_store()
        call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        (self.name,) = os.listdir(self.dir)
        self.plain = Path(self.dir, self.name).read_bytes()

    def email(self):
        call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        return mail.outbox[0]

    def test_the_attachment_is_the_encrypted_file_and_never_the_plain_one(self):
        message = self.email()
        ((name, content, kind),) = message.attachments
        self.assertEqual(name, self.name + ".enc")
        self.assertEqual(kind, "application/octet-stream")
        self.assertTrue(content.startswith(backup_crypto.MAGIC))
        self.assertEqual(backup_crypto.decrypt_bytes(content, PASSPHRASE), self.plain)
        everything = message.message().as_bytes()
        self.assertNotIn(self.plain[:40], everything)
        self.assertNotIn(PASSPHRASE.encode(), everything)  # the passphrase is never in the e-mail

    def test_the_mail_tells_the_reader_it_is_encrypted_and_how_to_restore_it(self):
        body = self.email().body
        self.assertIn("ATTACHMENT IS ENCRYPTED", body)
        self.assertIn("restore_db <file> --yes", body)
        self.assertIn("NOT this mailbox", body)
        self.assertNotIn(PASSPHRASE, body)

    @override_settings(BACKUP_PASSPHRASE="")
    def test_without_a_passphrase_nothing_is_sent(self):
        with self.assertRaises(CommandError) as caught:
            call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        text = str(caught.exception)
        self.assertIn("BACKUP_PASSPHRASE is not set", text)
        self.assertIn("never e-mailed unencrypted", text)
        self.assertIn("secrets.token_urlsafe(24)", text)
        self.assertEqual([m.attachments for m in mail.outbox], [[]] * len(mail.outbox))  # no backup left the server
        self.assertEqual([m.subject for m in mail.outbox], ["Backup failed"])             # only the short alert to the Owner

    @override_settings(BACKUP_PASSPHRASE="too short")
    def test_a_short_passphrase_sends_nothing_either(self):
        with self.assertRaises(CommandError) as caught:
            call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        self.assertIn("too short", str(caught.exception))
        self.assertEqual([m.attachments for m in mail.outbox], [[]] * len(mail.outbox))
        self.assertEqual([m.subject for m in mail.outbox], ["Backup failed"])

    def test_a_file_too_big_for_mail_is_not_attached_at_all_not_even_unencrypted(self):
        with mock.patch("core.management.commands.email_backup.MAX_EMAIL_BYTES", 10):
            message = self.email()
        self.assertEqual(message.attachments, [])
        self.assertIn("too big to attach", message.body)

    def test_the_local_nightly_files_on_the_server_are_unchanged_and_not_encrypted(self):
        self.email()
        self.assertEqual(Path(self.dir, self.name).read_bytes(), self.plain)
        self.assertEqual(os.listdir(self.dir), [self.name])  # email_backup wrote no new file

    @override_settings(BACKUP_PASSPHRASE="")
    def test_the_deployment_check_warns_when_the_passphrase_is_missing(self):
        ids = {w.id for w in checks.run_checks(include_deployment_checks=True)}
        self.assertIn("core.W004", ids)
        with override_settings(BACKUP_PASSPHRASE=PASSPHRASE):
            self.assertNotIn("core.W004", {w.id for w in checks.run_checks(include_deployment_checks=True)})


@override_settings(EMAIL_BACKEND=LOCMEM, BACKUP_PASSPHRASE=PASSPHRASE)
class RestoreFromTheEmailedFileTests(TransactionTestCase):
    """The real flow: the weekly e-mail arrives, its attachment is saved, and restore_db brings everything back."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        make_store()
        self.before = snapshot()
        call_command("backup_db", "--dir", self.dir, stdout=StringIO())
        call_command("email_backup", "--dir", self.dir, stdout=StringIO(), stderr=StringIO())
        name, content, _ = mail.outbox[0].attachments[0]
        self.emailed = Path(tempfile.mkdtemp(), name)  # as saved from the mailbox, far from the server's backups folder
        self.emailed.write_bytes(content)

    def damage_the_data(self):
        Dealer.objects.create(name="Added after the backup")
        User.objects.filter(username="staff1").delete()
        StoreSettings.objects.update(store_name="Changed")

    def restore(self, *extra, stdin_is_a_terminal=False):
        out = StringIO()
        with mock.patch("sys.stdin.isatty", return_value=stdin_is_a_terminal):
            call_command("restore_db", str(self.emailed), "--yes", *extra, stdout=out)
        return out.getvalue()

    def restore_dirs(self):
        return {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("restore_")}

    def test_restoring_the_file_from_the_email_gives_back_exactly_what_was_backed_up(self):
        self.damage_the_data()
        message = self.restore()
        self.assertIn("Backup restored", message)
        self.assertEqual(snapshot(), self.before)

    def test_the_passphrase_can_be_typed_when_it_is_not_in_env(self):
        self.damage_the_data()
        with override_settings(BACKUP_PASSPHRASE=""), mock.patch("core.management.commands.restore_db.getpass", return_value=PASSPHRASE) as ask:
            self.restore(stdin_is_a_terminal=True)
        ask.assert_called_once()
        self.assertEqual(snapshot(), self.before)

    def test_ask_passphrase_overrides_the_one_in_env(self):
        self.damage_the_data()
        with override_settings(BACKUP_PASSPHRASE=OTHER), mock.patch("core.management.commands.restore_db.getpass", return_value=PASSPHRASE) as ask:
            self.restore("--ask-passphrase", stdin_is_a_terminal=True)
        ask.assert_called_once()
        self.assertEqual(snapshot(), self.before)

    def test_a_wrong_passphrase_changes_nothing(self):
        self.damage_the_data()
        damaged = snapshot()
        with override_settings(BACKUP_PASSPHRASE=OTHER):
            with self.assertRaises(CommandError) as caught:
                self.restore()
        self.assertIn("passphrase is wrong, or the file is damaged", str(caught.exception))
        self.assertEqual(snapshot(), damaged)

    def test_no_passphrase_and_no_terminal_is_a_clear_error_and_changes_nothing(self):
        self.damage_the_data()
        damaged = snapshot()
        with override_settings(BACKUP_PASSPHRASE=""):
            with self.assertRaises(CommandError) as caught:
                self.restore()
        self.assertIn("This backup is encrypted. Set BACKUP_PASSPHRASE", str(caught.exception))
        self.assertEqual(snapshot(), damaged)

    def test_a_tampered_file_is_refused_and_changes_nothing(self):
        self.damage_the_data()
        damaged = snapshot()
        blob = bytearray(self.emailed.read_bytes())
        blob[len(blob) // 2] ^= 0x01
        self.emailed.write_bytes(bytes(blob))
        with self.assertRaises(CommandError):
            self.restore()
        self.assertEqual(snapshot(), damaged)

    def test_the_decrypted_copy_is_deleted_afterwards_also_when_the_restore_fails(self):
        before = self.restore_dirs()
        self.restore()
        self.assertEqual(self.restore_dirs(), before)
        with override_settings(BACKUP_PASSPHRASE=OTHER):
            with self.assertRaises(CommandError):
                self.restore()
        self.assertEqual(self.restore_dirs(), before)

    def test_the_passphrase_is_never_printed(self):
        output = self.restore()
        self.assertNotIn(PASSPHRASE, output)

    def test_a_plain_backup_file_is_still_restored_without_any_passphrase(self):
        (plain_name,) = [n for n in os.listdir(self.dir) if n.endswith(".json.gz")]
        self.damage_the_data()
        with override_settings(BACKUP_PASSPHRASE=""):
            call_command("restore_db", os.path.join(self.dir, plain_name), "--yes", stdout=StringIO())
        self.assertEqual(snapshot(), self.before)
