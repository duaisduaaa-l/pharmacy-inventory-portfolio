"""The database setting. PostgreSQL is the ONLY database this app supports: the real server, local development and the
tests all use it, because the app relies on real row locks (select_for_update) so that two people can never sell the
same last unit. DATABASE_URL is required, and it must be a PostgreSQL address.
"""
import warnings
from urllib.parse import urlsplit

import environ

from .setup_problem import SetupProblem


class DatabaseSettingProblem(SetupProblem):
    """DATABASE_URL is missing or is not a PostgreSQL address. manage.py shows just its message, without a traceback."""


HOW_TO_SET_IT = (
    "This app works only with PostgreSQL. Put a line like this in the .env file (copy .env.example to .env first):\n"
    "    DATABASE_URL=postgres://<user>:<password>@localhost:5432/<database>\n"
    "Use letters and numbers only in the password. To create a local database, follow\n"
    "'Run it on your computer (Windows)' in README.md (PostgreSQL must be installed and running)."
)


def postgres_database(url):
    """Turn DATABASE_URL into Django's database setting, or stop with a clear message. The URL is never printed in an
    error, because it contains the password."""
    url = (url or "").strip()
    if not url:
        raise DatabaseSettingProblem("DATABASE_URL is not set.\n" + HOW_TO_SET_IT)
    scheme = urlsplit(url).scheme or "(none)"
    try:
        with warnings.catch_warnings():
            # For an address it does not understand, django-environ prints a warning that contains the parsed address,
            # password included. Our own message below replaces it.
            warnings.simplefilter("ignore")
            config = environ.Env.db_url_config(url)
    except Exception:
        raise DatabaseSettingProblem(f"DATABASE_URL could not be read (it starts with '{scheme}://').\n" + HOW_TO_SET_IT) from None
    if not config.get("ENGINE", "").startswith("django.db.backends.postgresql"):
        raise DatabaseSettingProblem(f"DATABASE_URL must be a PostgreSQL address, but it starts with '{scheme}://'.\n" + HOW_TO_SET_IT)
    return config
