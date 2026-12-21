"""Shared API plumbing: login class and one simple error format for the whole API.

Every error looks like  {"detail": "A short message the screen can show."}
(validation errors also include "errors": {field: [messages]}).
"""
import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import Throttled

from . import throttle

logger = logging.getLogger(__name__)


# How often one logged-in person may use the heavier screens: (calls, seconds). Far above what a person does by hand
# (typing in a search box makes a call per pause), so they only stop a script that hammers the server.
LIMITS = {
    "import": (30, 15 * 60),            # reading and checking an Excel / CSV file
    "reports": (300, 5 * 60),
    "activity": (300, 5 * 60),
    "bills-search": (600, 5 * 60),
    "purchases-list": (300, 5 * 60),
    "history-preview": (30, 15 * 60),
}


def rate_limit(request, scope):
    """Answer 429 ("slow down") when this user has called `scope` more often than LIMITS allows."""
    limit, window = LIMITS[scope]
    if not throttle.allow(f"user-{scope}", request.user.pk, limit, window):
        raise Throttled(wait=window, detail="You are doing this too fast. Wait a few minutes and try again.")


class SessionAuth(SessionAuthentication):
    """Normal session login, but "not logged in" answers 401 (instead of 403),
    so the screen can tell "log in again" apart from "you are not allowed"."""

    def authenticate_header(self, request):
        return "Session"


def _first_message(data):
    """Pull the first readable message out of DRF's nested error data."""
    if isinstance(data, dict):
        for value in data.values():
            message = _first_message(value)
            if message:
                return message
    elif isinstance(data, (list, tuple)):
        for value in data:
            message = _first_message(value)
            if message:
                return message
    elif data:
        return str(data)
    return ""


def api_exception_handler(exc, context):
    # Imported here (not at the top) to avoid a circular import while DRF loads its settings.
    from rest_framework.response import Response
    from rest_framework.views import exception_handler

    # A rule broken inside a service (e.g. "payment more than due") becomes a plain 400 message.
    if isinstance(exc, DjangoValidationError):
        return Response({"detail": exc.messages[0]}, status=400)
    # Two people saved the same new thing in the same second (same dealer bill no., medicine, username ...):
    # the database's "no duplicates" rule stopped the second one. Say so plainly instead of a server error.
    if isinstance(exc, IntegrityError):
        logger.warning("Database rule stopped a save on %s: %s", context["request"].path, exc)  # kept in logs/app.log
        return Response({"detail": "This was saved by someone else just now. Refresh the page (F5) and check."}, status=409)
    response = exception_handler(exc, context)
    if response is not None and response.status_code == 400 and isinstance(response.data, dict) \
            and "detail" not in response.data:
        response.data = {"detail": _first_message(response.data) or "Please check the form.", "errors": response.data}
    return response
