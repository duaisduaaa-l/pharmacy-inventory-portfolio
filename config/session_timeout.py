"""How long a logged-in user may sit idle before the session ends (the same rule for the Owner and the Receptionist).

Set SESSION_IDLE_SECONDS in .env to change it; without it the limit is one hour. The timer restarts on every request
(SESSION_SAVE_EVERY_REQUEST in settings.py), so someone who keeps working is never logged out.
"""
from django.core.exceptions import ImproperlyConfigured

DEFAULT_IDLE_SECONDS = 60 * 60
MIN_IDLE_SECONDS = 60  # below this, people would be logged out in the middle of a bill


def session_idle_seconds(raw):
    """Turn the SESSION_IDLE_SECONDS text from .env into a number of seconds. Empty or missing -> the default."""
    if raw is None or str(raw).strip() == "":
        return DEFAULT_IDLE_SECONDS
    try:
        seconds = int(str(raw).strip())
    except ValueError:
        raise ImproperlyConfigured(f"SESSION_IDLE_SECONDS must be a whole number of seconds, not {raw!r}.") from None
    if seconds < MIN_IDLE_SECONDS:
        raise ImproperlyConfigured(f"SESSION_IDLE_SECONDS must be at least {MIN_IDLE_SECONDS} seconds (got {seconds}).")
    return seconds
