"""Talking to rclone for the off-site backup copy.

Only three rclone commands are ever used, and none of them deletes anything on the remote:
  copyto   upload one file (with --immutable, so an existing remote file is never overwritten)
  lsjson   list a remote folder, to check that an uploaded file is there and has the right size
  lsf      list the dated run folders, so check_backups can see how old the newest off-site copy is
The remote's own lifecycle rule (see docs/BACKUP_AND_RESTORE.md) removes old copies, so the key given to the server can be upload-only.

Layout on the remote (every run puts the database copy and the photo copy into ONE folder, so the two always match in time):
  daily/<YYYY-MM-DD-HHMM>/backup-....json.gz.enc  and  media-....tar.gz.enc
  monthly/<YYYY-MM-DD-HHMM>/...                    a second copy, made on the 1st of the month, kept longer by the lifecycle rule
"""
import json
import re
import shlex
import subprocess
from datetime import datetime

from django.conf import settings

ALLOWED_COMMANDS = ("copyto", "lsjson", "lsf")  # nothing that deletes, moves or syncs
RUN_FOLDER = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-(\d{4})/?$")
DIRECTORY_NOT_FOUND = 3  # rclone's exit code for "that folder does not exist (yet)"


class OffsiteError(Exception):
    """An rclone call failed. The message is a plain sentence for the alert e-mail."""


def rclone_program():
    value = settings.OFFSITE_RCLONE
    return list(value) if isinstance(value, (list, tuple)) else shlex.split(value)


def remote_base():
    """OFFSITE_REMOTE as a prefix that a path can be appended to ("b2crypt:" and "b2:bucket" both work)."""
    remote = settings.OFFSITE_REMOTE.strip()
    return remote if remote.endswith(":") else remote.rstrip("/") + "/"


def run_rclone(args, ok_codes=(0,)):
    """Run one rclone command. Returns the finished process. Raises OffsiteError if it cannot start, takes too long or fails."""
    if args[0] not in ALLOWED_COMMANDS:
        raise OffsiteError(f"rclone {args[0]} is not allowed here (the off-site copy only uploads and lists).")
    timeout = settings.OFFSITE_TIMEOUT_SECONDS
    try:
        result = subprocess.run([*rclone_program(), *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise OffsiteError("rclone is not installed on this server (or OFFSITE_RCLONE points to a wrong path).") from None
    except subprocess.TimeoutExpired:
        raise OffsiteError(f"rclone {args[0]} took longer than {timeout} seconds and was stopped.") from None
    if result.returncode not in ok_codes:
        detail = " ".join((result.stderr or result.stdout or "no message").split())[-300:]
        raise OffsiteError(f"rclone {args[0]} failed (exit code {result.returncode}): {detail}")
    return result


def upload(local_path, remote_folder, name):
    """Upload one file into remote_folder (a path under the remote, such as "daily/2026-12-14-0230")."""
    run_rclone(["copyto", "--immutable", local_path, f"{remote_base()}{remote_folder}/{name}"])


def check_uploaded(remote_folder, name, size):
    """Prove the file is on the remote with the right size. Raises OffsiteError if not."""
    result = run_rclone(["lsjson", f"{remote_base()}{remote_folder}/"])
    try:
        entries = json.loads(result.stdout or "[]")
        found = next((e for e in entries if e.get("Name") == name), None)
    except (ValueError, AttributeError):
        raise OffsiteError(f"rclone lsjson gave an answer that could not be read, so {name} could not be checked.") from None
    if found is None:
        raise OffsiteError(f"{name} was uploaded but it is NOT on the remote in {remote_folder}/.")
    if found.get("Size") != size:
        raise OffsiteError(f"{name} is on the remote but its size is {found.get('Size')} bytes, not {size} bytes.")


def newest_run(prefix="daily"):
    """The datetime in the name of the newest run folder under `prefix`, or None if there is none yet."""
    result = run_rclone(["lsf", "--dirs-only", f"{remote_base()}{prefix}/"], ok_codes=(0, DIRECTORY_NOT_FOUND))
    runs = []
    for line in result.stdout.splitlines():
        match = RUN_FOLDER.match(line.strip())
        if match:
            year, month, day, hhmm = match.groups()
            runs.append(datetime(int(year), int(month), int(day), int(hhmm[:2]), int(hhmm[2:])))
    return max(runs) if runs else None
