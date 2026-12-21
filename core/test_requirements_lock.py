"""requirements.lock pins every package (with hashes) and stays on the Django 5.2 LTS line."""
import re
from importlib import metadata
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_entries():
    """{package: (version, [hashes])} from requirements.lock."""
    text = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    entries = {}
    for block in re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text):
        match = re.match(r"([A-Za-z0-9_.-]+)==([^\s;\\]+)", block)
        if match:
            entries[normal(match.group(1))] = (match.group(2), re.findall(r"--hash=sha256:([0-9a-f]{64})", block))
    return entries


def top_level_requirements():
    names = []
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            names.append(normal(re.match(r"[A-Za-z0-9_.\[\]-]+", line).group(0).split("[")[0]))
    return names


class RequirementsLockTests(SimpleTestCase):
    def test_every_package_in_requirements_txt_is_pinned_in_the_lock(self):
        entries = lock_entries()
        missing = [n for n in top_level_requirements() if n not in entries]
        self.assertEqual(missing, [])

    def test_every_pin_has_an_exact_version_and_at_least_one_sha256_hash(self):
        entries = lock_entries()
        self.assertGreaterEqual(len(entries), 15)
        for name, (version, hashes) in entries.items():
            self.assertRegex(version, r"^\d+(\.\d+)*", name)
            self.assertTrue(hashes, f"{name} has no hash")

    def test_no_line_of_the_lock_is_an_unpinned_requirement(self):
        for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
            if line and not line.startswith((" ", "#")):
                self.assertRegex(line, r"^[A-Za-z0-9_.-]+==\S+", line)

    def test_django_stays_on_the_5_2_lts_line_in_both_files(self):
        self.assertTrue(lock_entries()["django"][0].startswith("5.2."), lock_entries()["django"][0])
        self.assertRegex((ROOT / "requirements.txt").read_text(encoding="utf-8"), r"Django>=5\.2,<5\.3")

    def test_what_is_needed_on_python_3_12_but_not_3_14_is_in_the_lock_with_its_marker(self):
        text = (ROOT / "requirements.lock").read_text(encoding="utf-8")
        self.assertRegex(text, r"typing-extensions==\S+ ; python_full_version < '3\.13'")  # psycopg needs it before Python 3.13
        self.assertRegex(text, r"gunicorn==\S+ ; sys_platform != 'win32'")
        self.assertRegex(text, r"tzdata==\S+ ; sys_platform == 'win32'")

    def test_the_packages_running_the_tests_are_the_pinned_ones(self):
        """On the server and on a computer set up from the lock, what is installed is exactly what is pinned."""
        entries = lock_entries()
        for name in ("django", "djangorestframework", "psycopg", "cryptography", "pillow", "whitenoise", "openpyxl", "django-environ"):
            self.assertEqual(metadata.version(name), entries[name][0], f"{name}: installed version differs from requirements.lock")
