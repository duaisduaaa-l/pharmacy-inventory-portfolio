"""Small validators used by the User model and by the password rules."""
import re

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

# Username: lowercase letters, numbers, dot, underscore only.
username_validator = RegexValidator(
    regex=r"^[a-z0-9._]+$",
    message="Username can only have lowercase letters, numbers, dot (.) and underscore (_).",
)

# Phone: exactly 10 digits (Indian mobile number without +91).
phone_validator = RegexValidator(
    regex=r"^\d{10}$",
    message="Enter a 10-digit phone number.",
)


class NumberAndSymbolValidator:
    """Password rule: must contain at least one number and one symbol.

    Plugged into AUTH_PASSWORD_VALIDATORS in settings.py, so it runs everywhere
    Django checks a new password (set password, change password, reset).
    """

    def validate(self, password, user=None):
        if not re.search(r"\d", password):
            raise ValidationError("Add at least one number.", code="no_number")
        # A "symbol" is anything that is not a letter, a number or a space.
        if not re.search(r"[^\w\s]|_", password):
            raise ValidationError("Add at least one symbol like @ or _.", code="no_symbol")

    def get_help_text(self):
        return "Your password must contain at least one number and one symbol."
