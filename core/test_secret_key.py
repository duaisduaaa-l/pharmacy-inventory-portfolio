"""A weak or placeholder SECRET_KEY stops the app on a real server (DEBUG off), with a message and without a traceback."""
import os
import secrets
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from config.secret_key import MIN_LENGTH, check_secret_key, weak_secret_key_reason
from config.setup_problem import SetupProblem

GOOD = secrets.token_urlsafe(50)


class WeakKeyRulesTests(SimpleTestCase):
    def test_a_long_random_key_is_fine(self):
        for _ in range(20):
            self.assertIsNone(weak_secret_key_reason(secrets.token_urlsafe(50)))

    def test_the_dummy_key_of_env_example_is_refused(self):
        example = Path(settings.BASE_DIR, ".env.example").read_text(encoding="utf-8")
        dummy = next(line.split("=", 1)[1].strip() for line in example.splitlines() if line.startswith("SECRET_KEY="))
        self.assertIsNotNone(weak_secret_key_reason(dummy))
        self.assertIsNotNone(weak_secret_key_reason(dummy * 3))  # made long enough, still a placeholder

    def test_each_kind_of_weak_key_is_refused_with_its_own_reason(self):
        cases = {"": "0 characters", "short": "5 characters", "x" * (MIN_LENGTH - 1): "49 characters",
                 "k" * 80: "1 different characters", "abc" * 30: "3 different characters",
                 "django-insecure-" + secrets.token_urlsafe(40): "placeholder",
                 "Aa1" + "change-me-to-a-long-random-string" + secrets.token_urlsafe(30): "placeholder"}
        for key, expected in cases.items():
            self.assertIn(expected, weak_secret_key_reason(key), key[:20])

    def test_exactly_the_minimum_length_with_enough_different_characters_is_accepted(self):
        key = ("abcdefghijklmnopqrstuvwxyz" * 2)[:MIN_LENGTH]
        self.assertIsNone(weak_secret_key_reason(key))

    def test_the_message_never_contains_the_key(self):
        key = "short-secret-VALUE-12345"
        with self.assertRaises(SetupProblem) as caught:
            check_secret_key(key)
        self.assertNotIn(key, str(caught.exception))
        self.assertIn("secrets.token_urlsafe(50)", str(caught.exception))


class AppRefusesToStartTests(SimpleTestCase):
    """Runs manage.py the way the real server does, with the .env file's own values overridden."""

    def manage(self, secret_key, debug, *args):
        env = {**os.environ, "SECRET_KEY": secret_key, "DEBUG": debug, "ADMIN_URL": "manage-7f3k9q/"}
        return subprocess.run([sys.executable, "manage.py", *(args or ("check",))], cwd=settings.BASE_DIR, env=env,
                              capture_output=True, text=True, timeout=120)

    def test_a_placeholder_key_with_debug_off_stops_the_app_with_a_clear_message(self):
        result = self.manage("change-me-to-a-long-random-string", "False")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY is too weak", result.stderr)
        self.assertIn("token_urlsafe(50)", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("change-me-to-a-long-random-string", result.stderr)

    def test_every_command_is_stopped_not_only_check(self):
        for command in ("migrate", "runserver", "backup_db"):
            result = self.manage("k" * 80, "False", command)
            self.assertNotEqual(result.returncode, 0, command)
            self.assertIn("SECRET_KEY is too weak", result.stderr, command)

    def test_a_strong_key_with_debug_off_starts(self):
        self.assertEqual(self.manage(GOOD, "False").returncode, 0)

    def test_a_weak_key_while_developing_is_allowed(self):
        self.assertEqual(self.manage("change-me-to-a-long-random-string", "True").returncode, 0)

    def test_the_default_for_debug_is_off_so_a_forgotten_setting_is_safe(self):
        text = Path(settings.BASE_DIR, "config/settings.py").read_text(encoding="utf-8")
        self.assertIn('DEBUG = env.bool("DEBUG", default=False)', text)
