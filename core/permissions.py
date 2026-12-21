"""Who may call an API endpoint. Every permission check happens here on the server.

    IsLoggedIn  - any logged-in user, even one who still has to set a first password
    IsAppUser   - logged in AND has already set their own password (Owner or Receptionist)
    IsOwner     - an Owner only

Not logged in -> 401. Logged in but not allowed -> 403.
"""
from django.conf import settings
from rest_framework.permissions import BasePermission

from accounts.models import User


def can_see_buy_price(user):
    """The single place that decides who may see what the shop paid for its stock. Owner: always. Receptionist: only when
    the Owner has switched RECEPTIONIST_SEES_BUY_PRICE on in .env."""
    return user.role == User.Role.OWNER or settings.RECEPTIONIST_SEES_BUY_PRICE


class IsLoggedIn(BasePermission):
    message = "Please log in."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active)


class IsAppUser(IsLoggedIn):
    message = "Set your new password first."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and not request.user.must_change_password


class IsOwner(IsAppUser):
    message = "Only the Owner can do this."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == User.Role.OWNER
