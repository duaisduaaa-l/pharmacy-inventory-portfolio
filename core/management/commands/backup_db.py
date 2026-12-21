"""Save a copy of the whole database on the server.  Usage:

    python manage.py backup_db                run every night (cron / PythonAnywhere scheduled task)
    python manage.py backup_db --keep-days 7  keep fewer days than BACKUP_KEEP_DAYS this once
    python manage.py backup_db --dir PATH     save into another folder

What it does:
  1. writes backups/backup-YYYY-MM-DD-HHMM.json.gz  (all bills, stock, users, the activity log ...)
  2. checks the file can be read back
  3. deletes backups older than BACKUP_KEEP_DAYS days (default 14): a rolling set of local copies

It never sends email. The copy that leaves the server is made by `python manage.py email_backup`, which emails the
newest file once a week. See docs/BACKUP_AND_RESTORE.md.
To restore: python manage.py restore_db <file> --yes.
The backup contains patient names and password hashes: keep it only in the owner's own mailbox / folders.
"""
import gzip
import json
import os
import re
from datetime import datetime, timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.backup_alerts import alert_on_failure

FILE_PATTERN = re.compile(r"^backup-(\d{4})-(\d{2})-(\d{2})-\d{4}\.json\.gz$")
# What is NOT saved: things Django recreates by itself or that are only temporary.
EXCLUDE = ["contenttypes", "auth.permission", "sessions", "admin.logentry"]


def write_backup(directory):
    """Dump the database into a new dated .json.gz file in `directory`. Returns (path, number of records)."""
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, f"backup-{timezone.localtime():%Y-%m-%d-%H%M}.json.gz")
    try:
        with gzip.open(path, "wt", encoding="utf-8") as out:
            call_command("dumpdata", natural_foreign=True, natural_primary=True, exclude=EXCLUDE, stdout=out)
        try:
            os.chmod(path, 0o600)  # only the server's own user may read it (no effect on Windows)
        except OSError:
            pass
        with gzip.open(path, "rt", encoding="utf-8") as check:  # prove the file can be read back
            records = len(json.load(check))
    except BaseException:
        # A half-written file must not sit in the folder looking like a good backup.
        try:
            os.remove(path)
        except OSError:
            pass
        raise
    return path, records


def delete_old_backups(directory, keep_days):
    """Remove backup files older than `keep_days` days. Returns how many were removed."""
    limit = timezone.localdate() - timedelta(days=keep_days)
    removed = 0
    for name in os.listdir(directory):
        match = FILE_PATTERN.match(name)
        if match and datetime(*map(int, match.groups())).date() < limit:
            os.remove(os.path.join(directory, name))
            removed += 1
    return removed


def latest_backup(directory):
    """Path of the newest backup file in `directory`, or None. The file names start with the date and time, so the
    last name in alphabetical order is the newest."""
    if not os.path.isdir(directory):
        return None
    names = sorted(name for name in os.listdir(directory) if FILE_PATTERN.match(name))
    return os.path.join(directory, names[-1]) if names else None


def count_records(path):
    """Number of records in a backup file. Raises OSError, EOFError or ValueError if it cannot be read."""
    with gzip.open(path, "rt", encoding="utf-8") as backup:
        return len(json.load(backup))


class Command(BaseCommand):
    help = "Save a dated backup of the database on the server and delete the ones older than BACKUP_KEEP_DAYS. Sends no email."

    def add_arguments(self, parser):
        parser.add_argument("--keep-days", type=int, default=None,
                            help="Delete backups older than this many days (default: BACKUP_KEEP_DAYS in .env, which is 14).")
        parser.add_argument("--dir", default=None, help="Folder for the backup files (default: the backups folder).")

    @alert_on_failure("backup_db")  # a failed backup is e-mailed to ADMINS and the Owner as "Backup failed: <reason>"
    def handle(self, *args, **options):
        directory = options["dir"] or settings.BACKUP_DIR
        keep_days = options["keep_days"] if options["keep_days"] is not None else settings.BACKUP_KEEP_DAYS
        if keep_days < 1:
            # Checked first: a zero or negative number would delete the backup that is about to be made.
            raise CommandError(f"The number of days to keep must be at least 1 (it is {keep_days}). "
                               "Check BACKUP_KEEP_DAYS in .env. Nothing was changed.")
        try:
            path, records = write_backup(directory)
        except Exception as error:
            raise CommandError(f"The backup FAILED: {error}")
        size = os.path.getsize(path)
        removed = delete_old_backups(directory, keep_days)
        self.stdout.write(self.style.SUCCESS(f"Backup saved: {path} ({records} records, {size / 1024:.0f} KB). Old backups removed: {removed}."))
