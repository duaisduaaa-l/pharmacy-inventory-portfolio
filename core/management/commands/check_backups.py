"""E-mail a warning when the backups or the server look unhealthy.  Usage:

    python manage.py check_backups             run once a day (cron), a while after backup_db and offsite_backup
    python manage.py check_backups --dir PATH  look for the backups in another folder

It warns (to ADMINS and every active Owner) when:
  * there is no local backup, or the newest one is more than 2 days old (the nightly backup_db has stopped);
  * the newest off-site copy is more than 2 days old, or there is none, or the remote cannot be read
    (only when OFFSITE_REMOTE is set; if it is empty the off-site check is skipped and the output says so);
  * the disk is fuller than CHECK_MAX_DISK_PERCENT (default 80%);
  * less RAM than CHECK_MIN_FREE_RAM_MB (default 100 MB) is available (Linux only: elsewhere the RAM check is skipped).

When everything is fine it sends nothing. If the warning itself cannot be e-mailed, the command fails, so cron's own log shows it.
It only reads: it makes no backup and deletes nothing. See docs/BACKUP_AND_RESTORE.md.
"""
import os
import shutil
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import offsite
from core.backup_alerts import send_alert
from core.management.commands.backup_db import FILE_PATTERN, latest_backup
from core.management.commands.email_backup import STALE_AFTER_DAYS


def free_ram_mb():
    """Available RAM in MB from /proc/meminfo, or None where that file does not exist (not Linux)."""
    try:
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def disk_used_percent(path):
    """How full the disk that holds `path` is, like the Use% of `df` (the nearest existing folder is used)."""
    while path and not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    usage = shutil.disk_usage(path)
    return usage.used / (usage.used + usage.free) * 100 if usage.used + usage.free else 0.0


class Command(BaseCommand):
    help = "E-mail a warning if the newest local or off-site backup is older than 2 days, or the disk or RAM is nearly full."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=None, help="Folder that holds the backup files (default: the backups folder).")

    def local_problem(self, directory):
        path = latest_backup(directory)
        if path is None:
            return f"There is no local backup file in {directory}. The nightly backup_db has never run, or it is writing somewhere else."
        name = os.path.basename(path)
        age = (timezone.localdate() - datetime(*map(int, FILE_PATTERN.match(name).groups())).date()).days
        if age > STALE_AFTER_DAYS:
            return f"The newest local backup ({name}) is {age} days old. The nightly backup_db may have stopped."
        return None

    def offsite_problem(self):
        try:
            newest = offsite.newest_run("daily")
        except offsite.OffsiteError as error:
            return f"The off-site copy could not be checked: {error}"
        if newest is None:
            return "There is no off-site copy yet on the remote (no daily/ folder). offsite_backup has never worked."
        age = (timezone.localdate() - newest.date()).days
        if age > STALE_AFTER_DAYS:
            return f"The newest off-site copy is {age} days old (daily/{newest:%Y-%m-%d-%H%M}). offsite_backup may have stopped."
        return None

    def handle(self, *args, **options):
        directory = str(options["dir"] or settings.BACKUP_DIR)
        problems = []
        local = self.local_problem(directory)
        if local:
            problems.append(local)
        if settings.OFFSITE_REMOTE.strip():
            remote = self.offsite_problem()
            if remote:
                problems.append(remote)
        else:
            self.stdout.write("Off-site check skipped: OFFSITE_REMOTE is empty in .env.")

        used = disk_used_percent(directory)
        if used > settings.CHECK_MAX_DISK_PERCENT:
            problems.append(f"The disk is {used:.0f}% full (the limit is {settings.CHECK_MAX_DISK_PERCENT}%). Free some space before backups start to fail.")
        ram = free_ram_mb()
        if ram is None:
            self.stdout.write("RAM check skipped: this computer has no /proc/meminfo.")
        elif ram < settings.CHECK_MIN_FREE_RAM_MB:
            problems.append(f"Only {ram} MB of RAM is available (the limit is {settings.CHECK_MIN_FREE_RAM_MB} MB). Check the swap, the workers, or move to a bigger server.")

        if not problems:
            self.stdout.write(self.style.SUCCESS("Backups and server look fine. Nothing was e-mailed."))
            return
        body = "Backup warning:\n" + "".join(f"- {problem}\n" for problem in problems)
        for problem in problems:
            self.stderr.write(self.style.WARNING(problem))
        if not send_alert("Backup warning", body):
            raise CommandError("There are warnings (above) but the warning e-mail could NOT be sent. Check ADMINS, the Owner's email and the EMAIL_* lines.")
        self.stdout.write(f"{len(problems)} warning(s) e-mailed.")
