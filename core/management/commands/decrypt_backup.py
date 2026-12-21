"""Open one encrypted backup file (database or media) and save the plain file.  Usage:

    python manage.py decrypt_backup media-2026-12-14-0230.tar.gz.enc --out /tmp/media.tar.gz
    python manage.py decrypt_backup backup-2026-12-14-0200.json.gz.enc --out /tmp/backup.json.gz

This is for the restore drill and for getting the profile photos back (restore_db opens the database file by itself). The passphrase is
BACKUP_PASSPHRASE from .env, or it is asked for (typed hidden); it is never taken from the command line. A wrong passphrase or a damaged
file changes nothing. It refuses to overwrite an existing file. See docs/BACKUP_AND_RESTORE.md.
"""
import os
import sys
from getpass import getpass

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core import backup_crypto


class Command(BaseCommand):
    help = "Decrypt one encrypted backup file (.enc) into a plain file."

    def add_arguments(self, parser):
        parser.add_argument("file", help="The encrypted file (ends in .enc).")
        parser.add_argument("--out", required=True, help="Where to save the plain file (it must not exist yet).")
        parser.add_argument("--ask-passphrase", action="store_true",
                            help="Ask for the passphrase even if BACKUP_PASSPHRASE is set in .env.")

    def handle(self, *args, **options):
        source, target = options["file"], options["out"]
        if not os.path.isfile(source):
            raise CommandError(f"File not found: {source}")
        if os.path.exists(target):
            raise CommandError(f"{target} already exists. Choose a new name: nothing is overwritten.")
        if not backup_crypto.file_is_encrypted(source):
            raise CommandError("This is not an encrypted backup made by this app.")
        passphrase = "" if options["ask_passphrase"] else settings.BACKUP_PASSPHRASE
        if not passphrase:
            if not sys.stdin.isatty():
                raise CommandError("Set BACKUP_PASSPHRASE in .env, or run the command in a terminal where it can ask you for the passphrase.")
            passphrase = getpass("Backup passphrase (typing is hidden): ")
        with open(source, "rb") as locked:
            try:
                plain = backup_crypto.decrypt_bytes(locked.read(), passphrase)
            except backup_crypto.BackupCryptoError as error:
                raise CommandError(str(error))
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(plain)
        self.stdout.write(self.style.SUCCESS(f"Saved the plain file: {target} ({len(plain) / 1024:.0f} KB)."))
