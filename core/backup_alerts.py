"""Plain e-mail alerts for the backup jobs.

A backup that fails quietly is worse than no backup, because everybody thinks the data is safe. So when `backup_db`,
`email_backup` or `offsite_backup` fails, the reason is e-mailed to ADMINS (the developer) and to every active Owner as a
short plain message:  "Backup failed: <reason>".  `check_backups` uses the same path for its warnings.

The alert never hides the original problem: the command still fails with its own message afterwards. If the alert itself
cannot be sent (for example the mail server is the thing that is down), that is written to the log and nothing else happens.
"""
import logging
from functools import wraps

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import CommandError
from django.db import DatabaseError

from accounts.models import User

log = logging.getLogger("core.backup")
MAX_REASON_LENGTH = 500


def owner_emails():
    """Emails of the active Owners. If the database cannot be read (it may be the very reason the backup failed), log it and
    return nothing, so the ADMINS still get their alert."""
    try:
        return list(User.objects.filter(role=User.Role.OWNER, is_active=True).exclude(email="").values_list("email", flat=True))
    except DatabaseError:
        log.exception("Could not read the Owner emails from the database; the backup alert goes to ADMINS only.")
        return []


def alert_recipients():
    """Every ADMINS address and every active Owner's email, each once."""
    emails = [email for _name, email in settings.ADMINS if email]
    emails += owner_emails()
    seen, unique = set(), []
    for email in emails:
        if email.lower() not in seen:
            seen.add(email.lower())
            unique.append(email)
    return unique


def send_alert(subject, body):
    """E-mail `body` to the alert recipients. Returns True if it was sent, False if there was nobody to send it to or the mail
    server refused (that is logged). Never raises."""
    to = alert_recipients()
    if not to:
        log.error("Backup alert not sent, nobody to send it to (no ADMINS and no Owner email): %s", subject)
        return False
    try:
        EmailMessage(subject=subject, body=body, to=to).send()
    except Exception:
        log.exception("Backup alert could not be e-mailed: %s", subject)
        return False
    return True


def short(text):
    """One line, not too long (an error text can hold a whole rclone message)."""
    line = " ".join(str(text).split())
    return line if len(line) <= MAX_REASON_LENGTH else line[:MAX_REASON_LENGTH - 3] + "..."


def notify_failure(command_name, reason):
    return send_alert("Backup failed", f"Backup failed: {short(reason)}\n\nCommand: manage.py {command_name}\n")


def alert_on_failure(command_name):
    """Decorator for a management command's handle(): if it fails, e-mail "Backup failed: <reason>" and then fail as before."""
    def decorate(handle):
        @wraps(handle)
        def wrapper(self, *args, **options):
            try:
                return handle(self, *args, **options)
            except Exception as error:  # CommandError, and anything unexpected
                reason = str(error) or type(error).__name__
                if not isinstance(error, CommandError):
                    reason = f"{type(error).__name__}: {reason}"
                notify_failure(command_name, reason)
                raise
        return wrapper
    return decorate
