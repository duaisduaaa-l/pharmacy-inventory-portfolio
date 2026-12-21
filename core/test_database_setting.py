"""PostgreSQL is the only supported database, and DATABASE_URL is required."""
import os
import subprocess
import sys
import warnings
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import SimpleTestCase, TestCase

from config.database import postgres_database

SECRET = "pa55w0rdThatMustNeverBePrinted"


class PostgresDatabaseSettingTests(SimpleTestCase):
    def assertStops(self, url, *expected):
        with self.assertRaises(ImproperlyConfigured) as caught:
            postgres_database(url)
        message = str(caught.exception)
        for text in expected:
            self.assertIn(text, message)
        self.assertNotIn(SECRET, message)  # the URL holds the password: it is never printed
        self.assertIn("DATABASE_URL=postgres://", message)  # and the message says how to set it
        self.assertIn("README.md", message)

    def test_a_missing_url_stops_with_a_clear_message(self):
        self.assertStops("", "DATABASE_URL is not set")
        self.assertStops("   ", "DATABASE_URL is not set")
        self.assertStops(None, "DATABASE_URL is not set")

    def test_a_sqlite_address_is_refused(self):
        self.assertStops("sqlite:///db.sqlite3", "must be a PostgreSQL address", "'sqlite://'")

    def test_other_databases_are_refused_without_printing_the_password(self):
        self.assertStops(f"mysql://user:{SECRET}@localhost:3306/store", "must be a PostgreSQL address", "'mysql://'")

    def test_something_that_is_not_an_address_is_refused(self):
        with self.assertRaises(ImproperlyConfigured) as caught:
            postgres_database(f"not-a-url {SECRET}")
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertIn("DATABASE_URL=postgres://", str(caught.exception))

    def test_a_mistyped_address_does_not_leak_its_password_through_a_warning(self):
        # django-environ prints the parsed address (password included) as a warning for a scheme it does not know.
        for url in (f"postgress://store_user:{SECRET}@localhost:5432/store_db", f"not-a-url {SECRET}"):
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter("always")
                with self.assertRaises(ImproperlyConfigured):
                    postgres_database(url)
            self.assertEqual([str(w.message) for w in seen if SECRET in str(w.message)], [])

    def test_both_spellings_of_a_postgres_address_work(self):
        for scheme in ("postgres", "postgresql"):
            config = postgres_database(f"{scheme}://store_user:{SECRET}@localhost:5432/store_db")
            self.assertTrue(config["ENGINE"].endswith("postgresql"), config["ENGINE"])
            self.assertEqual((config["NAME"], config["USER"], config["HOST"], str(config["PORT"])),
                             ("store_db", "store_user", "localhost", "5432"))


class TheRunningAppUsesPostgresTests(TestCase):
    def test_the_tests_run_on_postgresql(self):
        self.assertEqual(connection.vendor, "postgresql")
        self.assertTrue(settings.DATABASES["default"]["ENGINE"].endswith("postgresql"))

    def test_the_settings_have_no_sqlite_left_in_them(self):
        text = Path(settings.BASE_DIR, "config/settings.py").read_text(encoding="utf-8").lower()
        self.assertNotIn("sqlite", text)
        self.assertNotIn("transaction_mode", text)

    def test_the_postgresql_driver_is_a_requirement(self):
        requirements = Path(settings.BASE_DIR, "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("psycopg", requirements)


class AppWithoutAProperDatabaseUrlTests(SimpleTestCase):
    """`manage.py` (so the app AND the tests) must stop with the friendly message, not a long confusing error."""

    def run_manage(self, database_url, *args):
        # An empty value in the environment wins over the .env file, so this works on a computer that has a real .env.
        env = {**os.environ, "DATABASE_URL": database_url}
        return subprocess.run([sys.executable, "manage.py", *args], cwd=settings.BASE_DIR, env=env,
                              capture_output=True, text=True, timeout=120)

    def test_the_app_will_not_start_without_it(self):
        result = self.run_manage("", "check")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DATABASE_URL is not set", result.stderr)
        self.assertIn("DATABASE_URL=postgres://", result.stderr)
        self.assertNotIn("Traceback", result.stderr)  # a set-up mistake shows a message, not a wall of code

    def test_the_test_command_stops_the_same_way(self):
        result = self.run_manage("", "test", "core.test_database_setting")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DATABASE_URL is not set", result.stderr)

    def test_a_sqlite_address_stops_the_app_and_the_message_does_not_repeat_it(self):
        result = self.run_manage("sqlite:///some/secret/place.sqlite3", "check")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be a PostgreSQL address", result.stderr)
        self.assertNotIn("some/secret/place", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
