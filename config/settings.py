"""
Django settings for the homeopathic store inventory & billing app.

One settings file for both development and production.
Everything that changes between the two (or that is secret) is read from the
.env file, so no passwords or keys are ever written in the code.
See .env.example for the list of variables.
"""
import sys
from pathlib import Path

import environ

from config.database import postgres_database
from config.demo_guard import validate_demo_settings
from config.secret_key import check_secret_key
from config.session_timeout import session_idle_seconds

BASE_DIR = Path(__file__).resolve().parent.parent

# --- Read the .env file -------------------------------------------------------
env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")  # does nothing if the file is missing

# --- Core ---------------------------------------------------------------------
# SECRET_KEY has no default on purpose: the app refuses to start without it.
SECRET_KEY = env("SECRET_KEY")

# DEBUG defaults to False, so a forgotten setting is safe, not dangerous.
DEBUG = env.bool("DEBUG", default=False)

# Example in .env: ALLOWED_HOSTS=inventory.example.com
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
# Example in .env: CSRF_TRUSTED_ORIGINS=https://inventory.example.com
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# True only while `python manage.py test` runs. The tests must also pass on the real server, where .env has
# DEBUG=False and a secret ADMIN_URL, so the two settings that would break them are fixed for the test run.
TESTING = sys.argv[1:2] == ["test"]

# A short, repeating or placeholder SECRET_KEY on a real server (DEBUG off) would let anyone forge login sessions and
# password-reset codes, so the app refuses to start with one. Not checked while developing or during `manage.py test`.
if not DEBUG and not TESTING:
    check_secret_key(SECRET_KEY)

# The admin site lives on a non-obvious URL (set ADMIN_URL in .env, e.g. "manage-7f3k/").
ADMIN_URL = "admin/" if TESTING else env("ADMIN_URL", default="admin/")

# Public demo site only: shows sample logins, blocks risky actions, can be reset every night with `seed_demo --reset`.
# It needs TWO settings (see config/demo_guard.py), so it can never be switched on by accident on the real store.
DEMO_MODE = validate_demo_settings(env.bool("DEMO_MODE", default=False), env("DEMO_MODE_CONFIRM", default=""))

# --- Apps ---------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "accounts",   # users, roles, passwords
    "core",       # store settings, activity log
    "inventory",  # dealers, medicines, batches, purchases, payments
    "billing",    # bills and bill numbers
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.SecurityHeadersMiddleware",  # Content-Security-Policy and friends
    "core.middleware.NullByteGuardMiddleware",  # a %00 in a search box would be a server error
    # WhiteNoise serves the CSS/JS files in production without extra setup.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Database -----------------------------------------------------------------
# PostgreSQL is the only supported database (the app, the tests and local development). DATABASE_URL is required:
#   postgres://user:password@localhost:5432/dbname
# If it is missing or is not a PostgreSQL address, the app stops with a message that says how to set it.
DATABASES = {
    "default": postgres_database(env("DATABASE_URL", default="")),
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Users and passwords --------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"  # custom user model, defined in accounts/models.py

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    # Our own rule: at least one number and one symbol.
    {"NAME": "accounts.validators.NumberAndSymbolValidator"},
]

# Tests only: a fast (weak) password hasher so the test run takes seconds, not minutes.
# This switches on ONLY when the command is `manage.py test`, never for the running app.
if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# --- Sessions -----------------------------------------------------------------
# Idle timeout: everyone (Owner and Receptionist) is logged out after this many seconds without a request. Default 1 hour,
# change it with SESSION_IDLE_SECONDS in .env. SAVE_EVERY_REQUEST restarts the timer on every request, so people who are
# working stay logged in.
SESSION_IDLE_SECONDS = session_idle_seconds(env("SESSION_IDLE_SECONDS", default=""))
SESSION_COOKIE_AGE = SESSION_IDLE_SECONDS
SESSION_SAVE_EVERY_REQUEST = True
# Written out on purpose (these are also Django's defaults): JavaScript can never read the login cookie, and other
# websites cannot make the browser send it along with a form they post to us.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
# CSRF_COOKIE_HTTPONLY stays False on purpose: static/js/app.js reads the token from this cookie and sends it back in
# the X-CSRFToken header with every change. The token alone cannot log anyone in.

# --- Language and time ----------------------------------------------------------
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"  # times are stored in UTC and shown in IST
USE_I18N = True
USE_TZ = True

# --- Static and media files -----------------------------------------------------
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"  # `collectstatic` copies files here
STATIC_ROOT.mkdir(exist_ok=True)  # so WhiteNoise does not warn on a fresh checkout
# In development WhiteNoise serves files straight from the static/ folder (no collectstatic needed).
WHITENOISE_USE_FINDERS = DEBUG
WHITENOISE_AUTOREFRESH = DEBUG

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"  # profile photos are saved here

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# --- Django REST Framework ------------------------------------------------------
REST_FRAMEWORK = {
    # Session login + CSRF protection (no JWT).
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.api.SessionAuth"],
    "EXCEPTION_HANDLER": "core.api.api_exception_handler",
    # Every endpoint needs a logged-in user unless it says otherwise.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

# --- Cache (used for login lockout and forgot-password limits) -----------------------
# A database table, so it works with several server processes. Create it once with:
#   python manage.py createcachetable
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "django_cache",
        # Django's default keeps only 300 entries and throws the rest away. A lockout must not be thrown away
        # just because someone tried many different usernames, so keep far more (expired entries are still removed).
        "OPTIONS": {"MAX_ENTRIES": 100_000},
    },
}
# Trust the X-Forwarded-For header for the visitor's IP (only when behind our own proxy).
TRUST_PROXY_HEADERS = env.bool("TRUST_PROXY_HEADERS", default=False)

# --- Email ----------------------------------------------------------------------
# In development emails are printed in the terminal.
# In production set EMAIL_BACKEND to the SMTP backend and fill the EMAIL_* values in .env.
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Store <noreply@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL  # sender address for error emails

# People who get an email when the server hits an error (production).
# Format in .env: ADMINS=Name:email@example.com,Other:other@example.com
ADMINS = [tuple(item.split(":", 1)) for item in env.list("ADMINS", default=[]) if ":" in item]

# --- Backups (backup_db every night, email_backup once a week) -----------------------------
BACKUP_DIR = Path(env("BACKUP_DIR", default=str(BASE_DIR / "backups")))
BACKUP_KEEP_DAYS = env.int("BACKUP_KEEP_DAYS", default=14)  # local backup files older than this many days are deleted
# Who gets the weekly backup email (email_backup). Empty = every active Owner's email.
BACKUP_EMAIL_TO = env.list("BACKUP_EMAIL_TO", default=[])
# The weekly backup e-mail is locked with this passphrase (at least 16 characters). Without it nothing is e-mailed.
# Keep a copy OUTSIDE the server: if it is lost, the e-mailed backups can never be opened.
BACKUP_PASSPHRASE = env("BACKUP_PASSPHRASE", default="")

# --- Off-site copy (offsite_backup) and the daily health check (check_backups) ---------------
# The rclone remote (and folder) that receives the encrypted database and photo copies, for example "b2crypt:" or "b2:my-bucket".
# Empty = the off-site copy is switched off (offsite_backup then does nothing). See docs/BACKUP_AND_RESTORE.md.
OFFSITE_REMOTE = env("OFFSITE_REMOTE", default="")
OFFSITE_RCLONE = env("OFFSITE_RCLONE", default="rclone")  # the rclone program (a full path is fine)
# A file is encrypted in memory, so a very big one could use up a small server's RAM: it is refused above this size.
OFFSITE_MAX_FILE_MB = env.int("OFFSITE_MAX_FILE_MB", default=200)
OFFSITE_TIMEOUT_SECONDS = env.int("OFFSITE_TIMEOUT_SECONDS", default=1800)  # one rclone call is stopped after this long
# check_backups warns when the disk is fuller than this, or when less RAM than this is free.
CHECK_MAX_DISK_PERCENT = env.int("CHECK_MAX_DISK_PERCENT", default=80)
CHECK_MIN_FREE_RAM_MB = env.int("CHECK_MIN_FREE_RAM_MB", default=100)

# --- Logging --------------------------------------------------------------------
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"require_debug_false": {"()": "django.utils.log.RequireDebugFalse"}},
    "formatters": {
        "standard": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_DIR / "app.log",
            "maxBytes": 1_000_000,
            "backupCount": 5,
            "formatter": "standard",
        },
        # Sends an email to ADMINS on a server error (only when DEBUG is False).
        "mail_admins": {"class": "django.utils.log.AdminEmailHandler", "level": "ERROR", "filters": ["require_debug_false"]},
    },
    "root": {"handlers": ["console", "file"], "level": "INFO"},
    "loggers": {
        "django.request": {"handlers": ["file", "mail_admins"], "level": "ERROR", "propagate": False},
    },
}

# --- Who sees the buy price ---------------------------------------------------------------
# The Receptionist never receives the buy price of stock (batches, dealer bills, orders, their totals) from the server.
# The Owner always does. If the Owner decides otherwise, set RECEPTIONIST_SEES_BUY_PRICE=True in .env. This is the only
# switch: the API and the screens both follow it (see can_see_buy_price in core/permissions.py).
RECEPTIONIST_SEES_BUY_PRICE = env.bool("RECEPTIONIST_SEES_BUY_PRICE", default=False)

# --- Security that is always on ---
SECURE_REFERRER_POLICY = "same-origin"
# Content-Security-Policy (see core/middleware.py). Only the app's own script may run, which stops injected scripts.
# Set CSP_ENABLED=False in .env to switch it off quickly if a screen ever fails to load.
CSP_ENABLED = env.bool("CSP_ENABLED", default=True)

# --- Security (only when DEBUG is off, i.e. production) -------------------------
if not DEBUG:
    # HTTPS only. Can be switched off with SECURE_SSL_REDIRECT=False for a local production test.
    # (Off during `manage.py test`: the test client talks plain http, every answer would be a redirect.)
    SECURE_SSL_REDIRECT = False if TESTING else env.bool("SECURE_SSL_REDIRECT", default=True)
    # Nginx / PythonAnywhere tell Django the original request was HTTPS with this header.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000  # tell browsers to use HTTPS for 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
