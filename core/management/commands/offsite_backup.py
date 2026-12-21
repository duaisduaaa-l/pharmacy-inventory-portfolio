"""Upload an encrypted copy of the newest backup, and of the media/ folder, to storage outside the server.  Usage:

    python manage.py offsite_backup             run every night after backup_db (cron)
    python manage.py offsite_backup --dir PATH  look for the backup in another folder

What it does:
  1. takes the newest file that backup_db made and encrypts it with the same BACKUP_PASSPHRASE as the weekly e-mail
     (AES-256-GCM, core/backup_crypto.py);
  2. makes a tar.gz of media/ (the profile photos) in the same run and encrypts it the same way, so the two copies match in time;
  3. uploads both with rclone to OFFSITE_REMOTE, into one folder  daily/<date-time>/  (on the 1st of a month also into  monthly/<date-time>/);
  4. asks the remote for the folder and checks that every file is there with exactly the right size.

It only ever UPLOADS. It never deletes, moves or syncs anything on the remote: the bucket's lifecycle rule removes old copies, so the
key on this server can be upload-only (a thief who gets the server cannot wipe the off-site copies). The only plain-text copy it makes is a
temporary one in a private folder, which is removed when the command ends, also if it fails.

If OFFSITE_REMOTE is empty in .env it does nothing and says so. If anything fails, ADMINS and the Owner get "Backup failed: <reason>".
See docs/BACKUP_AND_RESTORE.md.
"""
import os
import shutil
import tarfile
import tempfile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import backup_crypto, offsite
from core.backup_alerts import alert_on_failure
from core.management.commands.backup_db import count_records, latest_backup


def count_files(folder):
    """How many files are inside `folder` (0 if it does not exist)."""
    return sum(len(files) for _root, _dirs, files in os.walk(folder)) if os.path.isdir(folder) else 0


def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # only this user can read it (no effect on Windows)
    with os.fdopen(fd, "wb") as out:
        out.write(data)


class Command(BaseCommand):
    help = "Encrypt the newest backup and the media/ folder and upload them with rclone to OFFSITE_REMOTE (upload only)."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=None, help="Folder that holds the backup files (default: the backups folder).")

    def encrypt_file(self, source, target, passphrase, label):
        """Encrypt `source` into `target`. A file above OFFSITE_MAX_FILE_MB is refused: it is encrypted in memory."""
        limit = settings.OFFSITE_MAX_FILE_MB * 1024 * 1024
        size = os.path.getsize(source)
        if size > limit:
            raise offsite.OffsiteError(f"the {label} is {size / 1024 / 1024:.0f} MB, above OFFSITE_MAX_FILE_MB ({settings.OFFSITE_MAX_FILE_MB}). "
                                       "It is not uploaded: raise the limit only if the server has the RAM for it.")
        with open(source, "rb") as plain:
            write_private(target, backup_crypto.encrypt_bytes(plain.read(), passphrase))
        return os.path.getsize(target)

    @alert_on_failure("offsite_backup")
    def handle(self, *args, **options):
        if not settings.OFFSITE_REMOTE.strip():
            self.stdout.write("Off-site backup is OFF: OFFSITE_REMOTE is empty in .env, so nothing was uploaded.")
            return
        problem = backup_crypto.passphrase_problem(settings.BACKUP_PASSPHRASE)
        if problem:
            raise CommandError(f"Nothing was uploaded: {problem} A backup is never uploaded unencrypted.")
        directory = options["dir"] or settings.BACKUP_DIR
        path = latest_backup(directory)
        if path is None:
            raise CommandError("Nothing was uploaded: there is no backup file in the backups folder. Run `python manage.py backup_db` first.")
        try:
            records = count_records(path)  # also proves the file can be read
        except (OSError, EOFError, ValueError) as error:
            raise CommandError(f"Nothing was uploaded: the newest backup file cannot be read ({error}).")

        run = timezone.localtime()
        stamp = f"{run:%Y-%m-%d-%H%M}"
        folders = [f"daily/{stamp}"] + ([f"monthly/{stamp}"] if run.day == 1 else [])
        passphrase = settings.BACKUP_PASSPHRASE
        work = tempfile.mkdtemp(prefix="offsite_")  # private to this user, removed below
        try:
            uploads = []  # (encrypted file, its name on the remote)
            name = os.path.basename(path) + ".enc"
            uploads.append((os.path.join(work, name), name))
            self.encrypt_file(path, uploads[0][0], passphrase, "database backup")

            media_root = str(settings.MEDIA_ROOT)
            photos = count_files(media_root)
            if photos:
                archive = os.path.join(work, "media.tar.gz")
                with tarfile.open(archive, "w:gz") as tar:
                    tar.add(media_root, arcname="media")
                media_name = f"media-{stamp}.tar.gz.enc"
                self.encrypt_file(archive, os.path.join(work, media_name), passphrase, "media archive")
                os.remove(archive)  # the plain archive is not kept
                uploads.append((os.path.join(work, media_name), media_name))
            else:
                self.stdout.write("Media: the media/ folder has no files, so no media archive was made.")

            for folder in folders:
                for local, remote_name in uploads:
                    size = os.path.getsize(local)
                    offsite.upload(local, folder, remote_name)
                    offsite.check_uploaded(folder, remote_name, size)
                    self.stdout.write(self.style.SUCCESS(f"Uploaded and checked: {folder}/{remote_name} ({size / 1024:.0f} KB)."))
        except offsite.OffsiteError as error:
            raise CommandError(f"The off-site copy FAILED: {error}")
        except (OSError, backup_crypto.BackupCryptoError) as error:
            raise CommandError(f"The off-site copy FAILED: {error}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.stdout.write(self.style.SUCCESS(
            f"Off-site copy done: {os.path.basename(path)} ({records} records)"
            + (f" and {photos} media file(s)" if photos else "") + f" in {' and '.join(folders)}."))
