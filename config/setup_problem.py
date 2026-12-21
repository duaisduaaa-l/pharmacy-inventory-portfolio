"""A mistake in the server's set-up (.env), as opposed to a bug in the code.

manage.py shows just the message of a SetupProblem, with no traceback, so a beginner reads what to fix instead of a
wall of Python. It is still an ImproperlyConfigured, so Django and gunicorn also refuse to start with it.
"""
from django.core.exceptions import ImproperlyConfigured


class SetupProblem(ImproperlyConfigured):
    """The .env file is missing something or has an unsafe value."""
