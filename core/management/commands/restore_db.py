"""Put a backup made by backup_db (or the encrypted copy from the weekly e-mail) back into the database.  Usage:

    python manage.py restore_db backups/backup-2026-11-16-0200.json.gz --yes
    python manage.py restore_db backup-2026-11-16-0200.json.gz.enc --yes      (the file from the weekly e-mail)

WARNING: this DELETES everything that is in the database now and loads the backup instead.
Best done on a fresh, empty database (see docs/BACKUP_AND_RESTORE.md). Everyone is logged out afterwards.

An encrypted file (.enc) is opened with the backup passphrase: BACKUP_PASSPHRASE from .env if it is set, otherwise the
command asks for it (typed hidden). It is never taken from the command line, where other people on the server could see
it. --ask-passphrase makes it ask even when .env has one. If the passphrase is wrong, nothing is changed.

Safety: the file is read and checked BEFORE anything is deleted, and the delete and the load happen in one
transaction. If the backup cannot be loaded, the database is left exactly as it was.
"""
import gzip
import json
import os
import shutil
import sys
import tempfile
from getpass import getpass

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core import backup_crypto


def check_backup_file(path):
    """Make sure `path` is a readable backup with records in it. Returns the number of records."""
    try:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as backup:
            records = json.load(backup)
    except (OSError, EOFError, ValueError) as error:
        raise CommandError(f"This file cannot be read as a backup ({error}). Nothing was changed.")
    if not isinstance(records, list) or not records or not all(isinstance(r, dict) and "model" in r for r in records):
        raise CommandError("This file is not a backup made by backup_db (or it is empty). Nothing was changed.")
    return len(records)


def readable_copy(path, ask=False):
    """(path to read, function that cleans up). A normal backup is read where it is. An encrypted one is opened with the
    passphrase into a private temporary file, which is deleted afterwards."""
    if not backup_crypto.file_is_encrypted(path):
        return path, lambda: None
    passphrase = "" if ask else settings.BACKUP_PASSPHRASE
    if not passphrase:
        if not sys.stdin.isatty():
            raise CommandError("This backup is encrypted. Set BACKUP_PASSPHRASE in .env, or run the command in a terminal where it "
                               "can ask you for the passphrase. Nothing was changed.")
        passphrase = getpass("Backup passphrase (typing is hidden): ")
    with open(path, "rb") as locked:
        try:
            plain = backup_crypto.decrypt_bytes(locked.read(), passphrase)
        except backup_crypto.BackupCryptoError as error:
            raise CommandError(str(error))
    folder = tempfile.mkdtemp(prefix="restore_")  # created readable by this user only
    readable = os.path.join(folder, "restore.json.gz")
    with open(readable, "wb") as out:
        out.write(plain)
    return readable, lambda: shutil.rmtree(folder, ignore_errors=True)


class Command(BaseCommand):
    help = "Replace ALL data with the contents of a backup file (also the encrypted file from the weekly e-mail)."

    def add_arguments(self, parser):
        parser.add_argument("file", help="Path of a backup-....json.gz file, or of the encrypted .json.gz.enc file.")
        parser.add_argument("--yes", action="store_true", help="I understand: delete the current data and restore the backup.")
        parser.add_argument("--ask-passphrase", action="store_true",
                            help="Ask for the passphrase of an encrypted file even if BACKUP_PASSPHRASE is set in .env.")

    def handle(self, *args, **options):
        path = options["file"]
        if not os.path.isfile(path):
            raise CommandError(f"File not found: {path}")
        if not options["yes"]:
            raise CommandError("This deletes everything in the database and loads the backup. "
                               "Run it again with --yes if that is what you want.")
        readable, cleanup = readable_copy(path, ask=options["ask_passphrase"])
        try:
            records = check_backup_file(readable)
            try:
                with transaction.atomic():  # delete + load together: a failed load brings the old data back
                    call_command("flush", interactive=False, verbosity=0)
                    call_command("loaddata", readable, verbosity=0)  # loaddata reads .json.gz files directly
            except CommandError:
                raise
            except Exception as error:
                raise CommandError(f"The backup could NOT be loaded ({error}). The database was left as it was.")
        finally:
            cleanup()
        self.stdout.write(self.style.SUCCESS(f"Backup restored ({records} records). Everyone has to log in again."))
