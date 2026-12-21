"""Input checks for the accounts API, and the JSON shape of a user.

The user JSON uses the same field names as the front-end demo
(id, name, username, role, phone, email, active, last, photo, mustChange, canSeeBuy),
so the screens need very few changes.
"""
import hashlib
import re

from django.conf import settings
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from core.demo import DEMO_USER_PREFIX
from core.permissions import can_see_buy_price

from .models import User

ROLE_BY_LABEL = {"Owner": User.Role.OWNER, "Receptionist": User.Role.RECEPTIONIST}


def user_json(user):
    """How a user is sent to the screens."""
    photo = f"/api/users/{user.pk}/photo/?v={hashlib.md5(user.photo.name.encode()).hexdigest()[:8]}" if user.photo else ""
    return {
        "id": str(user.pk),
        "name": user.name,
        "username": user.username,
        "role": user.get_role_display(),
        "phone": user.phone,
        "email": user.email,
        "active": user.is_active,
        "last": int(user.last_login.timestamp() * 1000) if user.last_login else 0,
        "photo": photo,
        "mustChange": user.must_change_password,
        # Whether this person may be shown buy prices. The server decides; the screens only follow.
        "canSeeBuy": can_see_buy_price(user),
    }


class PhoneField(serializers.CharField):
    """Accepts "00000 12345", "+91 00000-12345" etc. and keeps only the 10 digits."""

    default_error_messages = {"bad_phone": "Enter a 10-digit phone number."}

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not re.fullmatch(r"[\d\s+\-]+", value):
            self.fail("bad_phone")
        digits = re.sub(r"\D", "", value)
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        if len(digits) != 10:
            self.fail("bad_phone")
        return digits


def check_new_password(password, user=None):
    """Run the password rules (8+ characters, a number, a symbol, not too common)."""
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError(error.messages[0])
    return password


class PasswordField(serializers.CharField):
    """A password: never trimmed, never shown back."""

    def __init__(self, **kwargs):
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("write_only", True)
        kwargs.setdefault("max_length", 128)
        super().__init__(**kwargs)


def _name_field(**kw):
    return serializers.CharField(
        max_length=100,
        error_messages={"required": "Enter the full name.", "blank": "Enter the full name.", "null": "Enter the full name."},
        **kw,
    )


def _email_field():
    return serializers.EmailField(
        max_length=254,
        error_messages={
            "required": "Enter a valid email. The password reset code is sent there.",
            "blank": "Enter a valid email. The password reset code is sent there.",
            "invalid": "Enter a valid email. The password reset code is sent there.",
        },
    )


def _phone_field():
    return PhoneField(error_messages={"required": "Enter a 10-digit phone number.", "blank": "Enter a 10-digit phone number."})


class UniqueEmailMixin:
    """Email must be unique (ignoring upper/lower case). `self.instance` is the user being edited."""

    def validate_email(self, value):
        value = value.strip().lower()
        others = User.objects.filter(email__iexact=value)
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError("This email is already used.")
        return value


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, error_messages={"required": "Enter your username and password.", "blank": "Enter your username and password."})
    password = PasswordField(error_messages={"required": "Enter your username and password.", "blank": "Enter your username and password."})


class SetPasswordSerializer(serializers.Serializer):
    new_password = PasswordField(error_messages={"required": "Enter a new password.", "blank": "Enter a new password."})

    def validate_new_password(self, value):
        return check_new_password(value, self.context.get("user"))


class ChangePasswordSerializer(SetPasswordSerializer):
    current_password = PasswordField(error_messages={"required": "Enter your current password.", "blank": "Enter your current password."})


class ForgotRequestSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, error_messages={"required": "Enter your username.", "blank": "Enter your username."})


class ForgotVerifySerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    code = serializers.RegexField(r"^\d{6}$", error_messages={"invalid": "Enter the 6-digit code.", "required": "Enter the 6-digit code.", "blank": "Enter the 6-digit code."})
    new_password = PasswordField(error_messages={"required": "Enter a new password.", "blank": "Enter a new password."})

    def validate_new_password(self, value):
        # General rules only (no user yet): checked before the code is used, same for every username.
        return check_new_password(value)


class ProfileSerializer(UniqueEmailMixin, serializers.Serializer):
    """My Profile: a user can change only their own name, phone and email.
    Changing the email needs the current password (the view checks it), because the password reset code goes there."""

    name = _name_field()
    phone = _phone_field()
    email = _email_field()
    current_password = PasswordField(required=False, allow_blank=True, default="")


class UserCreateSerializer(UniqueEmailMixin, serializers.Serializer):
    name = _name_field()
    username = serializers.CharField(max_length=50)
    email = _email_field()
    phone = _phone_field()
    role = serializers.ChoiceField(choices=list(ROLE_BY_LABEL), error_messages={"invalid_choice": "Choose Owner or Receptionist.", "required": "Choose a role."})
    temp_password = PasswordField(error_messages={"required": "Enter a temporary password.", "blank": "Enter a temporary password."})

    def validate_username(self, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9._]{3,}", value):
            raise serializers.ValidationError("Username: at least 3 letters or numbers, no spaces.")
        if settings.DEMO_MODE and not value.startswith(DEMO_USER_PREFIX):
            value = DEMO_USER_PREFIX + value  # so the nightly demo reset can tell it is a demo user and remove it
        if len(value) > 50:
            raise serializers.ValidationError("Username: use 50 characters or fewer.")
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("This username is taken.")
        return value

    def validate_temp_password(self, value):
        return check_new_password(value)

    def validate_role(self, value):
        return ROLE_BY_LABEL[value]


class UserEditSerializer(UniqueEmailMixin, serializers.Serializer):
    """Owner edits another user: details and role (the username never changes)."""

    name = _name_field()
    email = _email_field()
    phone = _phone_field()
    role = serializers.ChoiceField(choices=list(ROLE_BY_LABEL), error_messages={"invalid_choice": "Choose Owner or Receptionist."})

    def validate_role(self, value):
        return ROLE_BY_LABEL[value]


class SetActiveSerializer(serializers.Serializer):
    active = serializers.BooleanField()


class ResetPasswordSerializer(serializers.Serializer):
    temp_password = PasswordField(error_messages={"required": "Enter a temporary password.", "blank": "Enter a temporary password."})

    def validate_temp_password(self, value):
        return check_new_password(value, self.context.get("user"))
