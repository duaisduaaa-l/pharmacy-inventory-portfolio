"""Files that must never reach the (public) repository are ignored by git, and none is tracked.
Skipped where the project is not a git checkout (for example a copy of the files on a server)."""
import shutil
import subprocess
import unittest
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)
HAS_GIT = shutil.which("git") is not None and (ROOT / ".git").exists()

MUST_BE_IGNORED = [
    ".env", ".env.production", ".env.local", ".env.bak", "logs/app.log", "logs/app.log.1", "logs/app.log.5",
    "backups/backup-2026-01-01-0200.json.gz", "backup-2026-01-01-0200.json.gz", "data/backup.json.gz",
    "backup-2026-01-01-0200.json.gz.enc", "media-2026-01-01.tar.gz", "dump.sql", "prod.dump", "db.sqlite3", "test_db.sqlite3",
    "key.pem", "server.key", "server.pfx", "server.p12", "id_rsa", "id_rsa.pub", "id_ed25519", "media/profile_photos/user1.png",
    "staticfiles/js/app.js", "CLAUDE.md", "reference/demo.html", "node_modules/pkg/index.js", ".venv/Scripts/python.exe",
]


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8")


@unittest.skipUnless(HAS_GIT, "not a git checkout")
class SecretFilesStayOutOfGitTests(SimpleTestCase):
    def test_every_sensitive_path_is_ignored(self):
        not_ignored = [p for p in MUST_BE_IGNORED if git("check-ignore", "-q", p).returncode != 0]
        self.assertEqual(not_ignored, [], "these would be committed by `git add .`")

    def test_the_dummy_env_example_is_the_only_env_file_that_is_tracked(self):
        self.assertNotEqual(git("check-ignore", "-q", ".env.example").returncode, 0, ".env.example must stay tracked")
        tracked = git("ls-files").stdout.splitlines()
        self.assertEqual([f for f in tracked if Path(f).name.startswith(".env")], [".env.example"])

    def test_no_secret_looking_file_is_tracked(self):
        tracked = git("ls-files").stdout.splitlines()
        bad_suffix = (".sql", ".dump", ".gz", ".enc", ".pem", ".key", ".pfx", ".p12", ".sqlite3", ".log")
        bad = [f for f in tracked if f.endswith(bad_suffix) or Path(f).name.startswith(("id_rsa", "id_ed25519"))
               or f.split("/")[0] in ("backups", "logs", "media", "staticfiles", "reference")]
        self.assertEqual(bad, [])
