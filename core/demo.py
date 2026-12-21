"""Demo mode helpers (the public demo site only; the real store never has DEMO_MODE on)."""
from django.conf import settings
from rest_framework.permissions import BasePermission

# Sample accounts shown on the demo login page. The passwords are public on purpose: this is fake data.
DEMO_ACCOUNTS = {
    "owner": {"username": "demo.owner", "password": "Demo@12345", "name": "Demo Owner"},
    "receptionist": {"username": "demo.staff", "password": "Demo@12345", "name": "Demo Receptionist"},
}
DEMO_USERNAMES = {a["username"] for a in DEMO_ACCOUNTS.values()} | {"demo.former"}
# Every username on the demo site starts with this, also the users a visitor adds (see UserCreateSerializer).
# The nightly reset wipes a database only if ALL its users have it, which is never true for a real store.
DEMO_USER_PREFIX = "demo."
NOT_IN_DEMO = "This is not available in the demo."


class NotInDemo(BasePermission):
    """Add to a view's permission_classes to switch the view off in demo mode (403)."""

    message = NOT_IN_DEMO

    def has_permission(self, request, view):
        return not settings.DEMO_MODE


def is_demo_account(user):
    """True for the sample accounts that must not be changed while DEMO_MODE is on."""
    return settings.DEMO_MODE and user.username in DEMO_USERNAMES


def public_info():
    """What the login page shows in demo mode (nothing at all otherwise)."""
    return {k: {"username": v["username"], "password": v["password"]} for k, v in DEMO_ACCOUNTS.items()}
