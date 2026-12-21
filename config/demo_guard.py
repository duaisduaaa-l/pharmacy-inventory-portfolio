"""Safety switch for the PUBLIC DEMO site.

Demo mode shows sample accounts on the login page, blocks risky actions, and lets `seed_demo --reset`
wipe the database every night. If it were switched on by accident on the real store's server, the store's
data could be wiped. So ONE setting is not enough: DEMO_MODE=True must be accompanied by a second setting,
DEMO_MODE_CONFIRM, with this exact sentence. Without it the app refuses to start.
"""
from django.core.exceptions import ImproperlyConfigured

CONFIRM_PHRASE = "yes-this-is-the-public-demo-site-not-the-real-store"


def validate_demo_settings(enabled, confirm):
    """Return `enabled` if it is allowed; stop the app with a clear message if it is not."""
    if enabled and confirm != CONFIRM_PHRASE:
        raise ImproperlyConfigured(
            "DEMO_MODE is on but DEMO_MODE_CONFIRM is not set correctly. Demo mode can wipe all data every night, "
            "so it needs a second confirmation. Only set it on the public demo site, never on the real store."
        )
    return enabled
