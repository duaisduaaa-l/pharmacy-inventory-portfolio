"""Email the NEWEST backup file to the owner.  Usage:

    python manage.py email_backup             run once a week (cron / PythonAnywhere scheduled task)
    python manage.py email_backup --dir PATH  look for the backup in another folder

The attachment is ENCRYPTED with the passphrase BACKUP_PASSPHRASE from .env (AES-256, see core/backup_crypto.py), because a
backup holds patient names and password hashes. Without that passphrase the command refuses to send anything: a backup is
never e-mailed in the clear.

It does not make a backup and it does not delete anything: the nightly `backup_db` makes the files and keeps the
last BACKUP_KEEP_DAYS days of them. This command only sends the newest one to BACKUP_EMAIL_TO
(default: every active Owner's email), so a copy exists outside the server. It is the only command that sends a backup
by email.

If the newest file is older than 2 days the nightly job is probably not running: the email is still sent, but the
command says so loudly (in its output and in the email). See docs/BACKUP_AND_RESTORE.md.
"""
import os
from datetime import datetime

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User
from core import backup_crypto
from core.backup_alerts import alert_on_failure
from core.management.commands.backup_db import FILE_PATTERN, count_records, latest_backup

STALE_AFTER_DAYS = 2
MAX_EMAIL_BYTES = 20 * 1024 * 1024  # most mailboxes refuse attachments over about 25 MB


def recipients():
    """BACKUP_EMAIL_TO if set, else the email of every active Owner."""
    if settings.BACKUP_EMAIL_TO:
        return settings.BACKUP_EMAIL_TO
    return list(User.objects.filter(role=User.Role.OWNER, is_active=True).exclude(email="").values_list("email", flat=True))


class BackupEmailProblem(Exception):
    """The backup file could not be emailed. `reason` is "no_recipient" or "send_failed"."""

    def __init__(self, reason, detail=""):
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


def send_backup_email(path, records, keep_days, passphrase, note=""):
    """Email one backup file, encrypted with `passphrase`, to BACKUP_EMAIL_TO (or every active Owner). Returns the list of
    addresses. Raises BackupEmailProblem."""
    to = recipients()
    if not to:
        raise BackupEmailProblem("no_recipient")
    size = os.path.getsize(path)
    message = EmailMessage(
        subject=f"Store backup {timezone.localdate():%d %b %Y}",
        body=(f"Backup of the store database ({records} records).\n"
              f"File: {os.path.basename(path)}\n\n"
              f"{note}"
              f"The server also keeps its own daily copies for the last {keep_days} days.\n"
              "THE ATTACHMENT IS ENCRYPTED. Without the backup passphrase nobody can open it, not even the developer,\n"
              "so keep the passphrase somewhere safe that is NOT this mailbox and NOT only on the server.\n"
              "To restore: save the file, then run  python manage.py restore_db <file> --yes  (it asks for the passphrase).\n"
              "See docs/BACKUP_AND_RESTORE.md in the project.\n"),
        to=to,
    )
    if size <= MAX_EMAIL_BYTES:
        with open(path, "rb") as f:
            locked = backup_crypto.encrypt_bytes(f.read(), passphrase)
        message.attach(os.path.basename(path) + ".enc", locked, "application/octet-stream")
    else:
        # Loud on purpose: nobody should believe this e-mail is the backup when it has no attachment.
        message.subject += " - NO ATTACHMENT: THE OFF-SITE COPY IS THE MAIN BACKUP"
        message.body = (
            f"!!! THIS BACKUP IS {size / 1024 / 1024:.0f} MB, TOO BIG TO ATTACH, SO THIS E-MAIL HAS NO BACKUP IN IT. !!!\n"
            "!!! THE OFF-SITE COPY (rclone, see docs/BACKUP_AND_RESTORE.md) IS NOW THE MAIN BACKUP. !!!\n"
            "Make sure the off-site copy works: python manage.py check_backups\n\n"
            + message.body
            + f"\nThe file is {size / 1024 / 1024:.0f} MB, too big to attach. It is saved on the server: {path}\n")
    try:
        message.send()
    except Exception as error:
        raise BackupEmailProblem("send_failed", str(error))
    return to


class Command(BaseCommand):
    help = "Email the newest backup file to the owner (run once a week). Makes and deletes nothing."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=None, help="Folder that holds the backup files (default: the backups folder).")

    @alert_on_failure("email_backup")  # a failed e-mail is reported to ADMINS and the Owner as "Backup failed: <reason>"
    def handle(self, *args, **options):
        directory = options["dir"] or settings.BACKUP_DIR
        problem = backup_crypto.passphrase_problem(settings.BACKUP_PASSPHRASE)
        if problem:
            raise CommandError(f"Nothing was emailed: {problem} A backup is never e-mailed unencrypted. Make a passphrase with:\n"
                               f"    {backup_crypto.HOW_TO_MAKE_A_PASSPHRASE}\n"
                               "put it in .env as BACKUP_PASSPHRASE=..., and keep a copy OUTSIDE the server (see docs/BACKUP_AND_RESTORE.md).")
        path = latest_backup(directory)
        if path is None:
            raise CommandError("Nothing was emailed: there is no backup file in the backups folder yet. "
                               "Run `python manage.py backup_db` first.")
        try:
            records = count_records(path)  # also proves the file can be read
        except (OSError, EOFError, ValueError) as error:
            raise CommandError(f"Nothing was emailed: the newest backup file cannot be read ({error}).")

        name = os.path.basename(path)
        made_on = datetime(*map(int, FILE_PATTERN.match(name).groups())).date()
        age_days = (timezone.localdate() - made_on).days
        note = ""
        if age_days > STALE_AFTER_DAYS:
            note = (f"WARNING: this is the newest backup the server has, and it is {age_days} days old. "
                    "The nightly backup may have stopped. Tell the developer.\n\n")
            self.stderr.write(self.style.WARNING(f"The newest backup is {age_days} days old. Is the nightly backup running?"))

        if os.path.getsize(path) > MAX_EMAIL_BYTES:
            self.stderr.write(self.style.WARNING("The backup is too big to attach: the e-mail has no attachment. THE OFF-SITE COPY IS THE MAIN BACKUP."))
        try:
            to = send_backup_email(path, records, settings.BACKUP_KEEP_DAYS, settings.BACKUP_PASSPHRASE, note=note)
        except BackupEmailProblem as problem:
            if problem.reason == "no_recipient":
                raise CommandError("Nothing was emailed: no Owner email found. Set BACKUP_EMAIL_TO in .env.")
            raise CommandError(f"The backup could NOT be emailed: {problem.detail}")
        self.stdout.write(self.style.SUCCESS(f"Backup {name} ({records} records) emailed to {', '.join(to)}."))
