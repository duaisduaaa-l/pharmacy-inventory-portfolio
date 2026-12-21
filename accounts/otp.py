"""Forgot-password codes: create and email a code, and check a code that was typed in."""
import logging
import secrets
from datetime import timedelta

from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from core.models import StoreSettings

from .models import PasswordResetOTP

logger = logging.getLogger(__name__)


def _hash(user, code):
    # Keyed hash (uses SECRET_KEY): a stolen database cannot be used to read the codes.
    return salted_hmac("accounts.otp", f"{user.pk}:{code}").hexdigest()


def send_code(user):
    """Make a new 6-digit code for the user and email it. Older unused codes stop working."""
    code = f"{secrets.randbelow(10 ** 6):06d}"
    with transaction.atomic():
        PasswordResetOTP.objects.filter(user=user, used=False).update(used=True)
        PasswordResetOTP.objects.create(
            user=user,
            code_hash=_hash(user, code),
            expires_at=timezone.now() + timedelta(minutes=PasswordResetOTP.LIFETIME_MINUTES),
        )
    store = StoreSettings.load()
    message = (
        f"Hello {user.name},\n\n"
        f"Your {store.store_name} password reset code is: {code}\n"
        f"It works for {PasswordResetOTP.LIFETIME_MINUTES} minutes. "
        "If you did not ask for it, ignore this email and do not share the code with anyone.\n"
    )
    try:
        send_mail(f"{store.store_name}: your password reset code", message, None, [user.email])
    except Exception:  # never show mail problems to the visitor (it would reveal the account exists)
        logger.exception("Could not send the password reset email to user id %s", user.pk)


def check_code(user, code):
    """True if `code` is the user's valid code. A wrong code uses up one of the 5 tries.
    On success the code is used up, so it cannot be used again."""
    with transaction.atomic():
        otp = (
            PasswordResetOTP.objects.select_for_update()
            .filter(user=user, used=False, expires_at__gt=timezone.now())
            .order_by("-created_at")
            .first()
        )
        if otp is None:
            return False
        if constant_time_compare(otp.code_hash, _hash(user, code)):
            otp.used = True
            otp.save(update_fields=["used"])
            return True
        otp.attempts += 1
        if otp.attempts >= PasswordResetOTP.MAX_ATTEMPTS:
            otp.used = True  # too many wrong tries: this code is dead
        otp.save(update_fields=["attempts", "used"])
        return False
