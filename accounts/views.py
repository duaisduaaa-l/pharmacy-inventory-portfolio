"""Login, logout, first-login password, forgot password (email code) and My Profile."""
import logging
import mimetypes
import uuid

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, password_validation, update_session_auth_hash
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404, HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core import throttle
from core.activity import log_activity
from core.models import ActivityLog
from core.demo import NOT_IN_DEMO, NotInDemo
from core.permissions import IsAppUser, IsLoggedIn

from . import otp
from .models import User
from .serializers import (
    ChangePasswordSerializer, ForgotRequestSerializer, ForgotVerifySerializer, LoginSerializer,
    ProfileSerializer, SetPasswordSerializer, user_json,
)

Action = ActivityLog.Action

logger = logging.getLogger(__name__)

LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 15 * 60
# Besides the lock for one username from one address (above), guessing is also limited in two wider ways:
LOGIN_IP_FAILURES = 30  # wrong passwords from ONE address, for any usernames, in 15 minutes: that address is locked
LOGIN_NEW_DEVICE_FAILURES = 20  # wrong passwords for ONE username from addresses that never logged in as them, in an hour
LOGIN_NEW_DEVICE_WINDOW = 60 * 60
KNOWN_DEVICE_SECONDS = 30 * 24 * 60 * 60  # an address that logged in as a user in the last 30 days is not locked out by strangers
OTP_VERIFY_PER_IP = 20  # codes typed from one address in 15 minutes
OTP_VERIFY_WRONG_PER_USERNAME = 10  # wrong codes for one username (from anywhere) in an hour, then it is locked for an hour
OTP_VERIFY_LOCK_SECONDS = 60 * 60
OTP_REQUESTS_PER_USERNAME = 3  # per 15 minutes
OTP_REQUESTS_PER_IP = 10  # per 15 minutes
OTP_WINDOW_SECONDS = 15 * 60
MAX_PHOTO_BYTES = 1_500_000  # 1.5 MB, same limit as the demo
PHOTO_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


def error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"detail": message}, status=code)


def wrong_current_password(user, password):
    """None when `password` is the user's own password. Otherwise an error answer to send back.
    A stranger at an unlocked screen could guess it, so 5 wrong tries lock this check for 15 minutes
    (the same rule as the login page). Used by Change password and by changing the email."""
    if throttle.is_locked("own-password", user.pk):
        return error("Too many wrong passwords. Try again after 15 minutes.", status.HTTP_429_TOO_MANY_REQUESTS)
    if user.check_password(password):
        throttle.clear("own-password", user.pk)
        return None
    throttle.record_failure("own-password", user.pk, LOGIN_MAX_FAILURES, LOGIN_LOCK_SECONDS)
    return error("Your current password is wrong.")


# csrf_protect: even the login form must carry the CSRF token (stops "login CSRF").
@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        username = data.validated_data["username"].strip().lower()
        password = data.validated_data["password"]
        # Lock per username + visitor address, so a stranger cannot lock the Owner out from far away.
        ip = throttle.client_ip(request)
        lock_value = f"{username}|{ip}"
        # An address that has logged in as this user before is "known". Strangers guessing from many addresses can lock
        # a username only for addresses that are NOT known, so the Owner at the shop keeps getting in.
        known_device = throttle.is_remembered("known-device", lock_value)

        if (throttle.is_locked("login", lock_value) or throttle.is_locked("login-ip", ip)
                or (not known_device and throttle.is_locked("login-user", username))):
            return error("Too many wrong attempts. Try again after 15 minutes.", status.HTTP_429_TOO_MANY_REQUESTS)

        user = authenticate(request, username=username, password=password)  # fails for inactive users too
        if user is None:
            inactive = User.objects.filter(username=username, is_active=False).first()
            if inactive and inactive.check_password(password):
                return error("This account is deactivated. Ask the Owner.", status.HTTP_403_FORBIDDEN)
            if throttle.record_failure("login", lock_value, LOGIN_MAX_FAILURES, LOGIN_LOCK_SECONDS) >= LOGIN_MAX_FAILURES:
                logger.warning("Login locked for 15 minutes after %s wrong tries: username=%r from %s",
                               LOGIN_MAX_FAILURES, username[:50], throttle.client_ip(request))
            if throttle.record_failure("login-ip", ip, LOGIN_IP_FAILURES, LOGIN_LOCK_SECONDS) >= LOGIN_IP_FAILURES:
                logger.warning("Logins from %s locked for 15 minutes after %s wrong passwords", ip, LOGIN_IP_FAILURES)
            if not known_device and throttle.record_failure(
                    "login-user", username, LOGIN_NEW_DEVICE_FAILURES, LOGIN_LOCK_SECONDS, LOGIN_NEW_DEVICE_WINDOW) >= LOGIN_NEW_DEVICE_FAILURES:
                logger.warning("Logins for username=%r from new addresses locked for 15 minutes after %s wrong passwords",
                               username[:50], LOGIN_NEW_DEVICE_FAILURES)
            # Same message whether the username exists or not.
            return error("Wrong username or password.")

        throttle.clear("login", lock_value)
        throttle.remember("known-device", lock_value, KNOWN_DEVICE_SECONDS)
        login(request, user)  # starts the session and updates last_login
        log_activity(user, Action.LOGGED_IN, "Logged in")
        return Response({"user": user_json(user)})


class LogoutView(APIView):
    permission_classes = [IsLoggedIn]

    def post(self, request):
        log_activity(request.user, Action.LOGGED_OUT, "Logged out")
        logout(request)
        return Response({"detail": "Logged out."})


class SetFirstPasswordView(APIView):
    """First login: the user replaces the temporary password the Owner gave them."""

    permission_classes = [IsLoggedIn]

    def post(self, request):
        user = request.user
        if not user.must_change_password:
            return error("You have already set your password.")
        data = SetPasswordSerializer(data=request.data, context={"user": user})
        data.is_valid(raise_exception=True)
        if user.check_password(data.validated_data["new_password"]):
            # Otherwise the "own" password would still be the one the Owner knows.
            return error("Choose a password that is different from the temporary one.")
        user.set_password(data.validated_data["new_password"])
        user.must_change_password = False
        user.save()
        update_session_auth_hash(request, user)  # keep this login session alive
        log_activity(user, Action.PASSWORD_CHANGED, f"{user.name} set their own password at first login")
        return Response({"user": user_json(user)})


class ChangePasswordView(APIView):
    permission_classes = [IsAppUser, NotInDemo]

    def post(self, request):
        user = request.user
        data = ChangePasswordSerializer(data=request.data, context={"user": user})
        data.is_valid(raise_exception=True)
        current, new = data.validated_data["current_password"], data.validated_data["new_password"]
        if (refused := wrong_current_password(user, current)):
            return refused
        if new == current:
            return error("New password must be different from the current one.")
        user.set_password(new)
        user.save()
        update_session_auth_hash(request, user)
        log_activity(user, Action.PASSWORD_CHANGED, f"{user.name} changed their password")
        return Response({"detail": "Password updated."})


class MeView(APIView):
    """GET: who am I (also used on page load). PATCH: edit my own name, phone and email."""

    def get_permissions(self):
        return [IsLoggedIn()] if self.request.method == "GET" else [IsAppUser()]

    def get(self, request):
        return Response({"user": user_json(request.user)})

    def patch(self, request):
        user = request.user
        data = ProfileSerializer(user, data=request.data)
        data.is_valid(raise_exception=True)
        details = dict(data.validated_data)
        password = details.pop("current_password")
        if details["email"] != user.email:
            if settings.DEMO_MODE:
                return error(NOT_IN_DEMO, status.HTTP_403_FORBIDDEN)  # emails stay as they are in the demo
            # The password reset code is sent to this address, so whoever can change it can take over the account.
            # Someone at a screen that was left open must not be able to do that without knowing the password.
            if not password:
                return error("Enter your current password to change your email.")
            if (refused := wrong_current_password(user, password)):
                return refused
        changed = {k: v for k, v in details.items() if getattr(user, k) != v}
        if changed:
            old_email = user.email
            for field, value in changed.items():
                setattr(user, field, value)
            user.save()
            if "email" in changed:
                # The password reset code goes to this address, so a change is highlighted for the Owner.
                log_activity(user, Action.PROFILE_UPDATED,
                             f"{user.name} changed their email from {old_email} to {user.email}", warn=True)
            else:
                log_activity(user, Action.PROFILE_UPDATED, f"{user.name} updated their profile")
        return Response({"user": user_json(user)})


class MyPhotoView(APIView):
    """POST: upload a profile photo (JPG, PNG, WebP or GIF, up to 1.5 MB). DELETE: remove it."""

    permission_classes = [IsAppUser]

    def post(self, request):
        upload = request.FILES.get("photo")
        if upload is None:
            return error("Choose a photo.")
        if upload.size > MAX_PHOTO_BYTES:
            return error("Pick a photo smaller than 1.5 MB.")
        # Open it with Pillow: this proves it is a real picture and tells us its true format.
        from PIL import Image

        try:
            image = Image.open(upload)
            image_format = image.format
            image.verify()
        except Exception:
            return error("This file is not a valid picture.")
        if image_format not in PHOTO_FORMATS:
            return error("Use a JPG, PNG, WebP or GIF picture.")
        upload.seek(0)

        user = request.user
        if user.photo:
            user.photo.delete(save=False)  # remove the old file from disk
        # A unique name on every upload changes the "?v=" value in user_json, so browsers
        # (UserPhotoView is cached for a day) never keep showing the old picture.
        user.photo.save(f"user{user.pk}-{uuid.uuid4().hex[:8]}.{image_format.lower()}", upload, save=True)
        log_activity(user, Action.PHOTO_CHANGED, "Profile photo updated")
        return Response({"user": user_json(user)})

    def delete(self, request):
        user = request.user
        if user.photo:
            user.photo.delete(save=True)
            log_activity(user, Action.PHOTO_CHANGED, "Profile photo removed")
        return Response({"user": user_json(user)})


class UserPhotoView(APIView):
    """Shows a user's photo. Only logged-in users can see photos (they are not public files)."""

    permission_classes = [IsAppUser]

    def get(self, request, pk):
        try:
            user = User.objects.get(pk=pk)
        except (User.DoesNotExist, ValueError):
            raise Http404
        if not user.photo:
            raise Http404
        content_type = mimetypes.guess_type(user.photo.name)[0] or "application/octet-stream"
        # Photos are small (max 1.5 MB): read the file, close it, then send it.
        with user.photo.open("rb") as photo_file:
            response = HttpResponse(photo_file.read(), content_type=content_type)
        response["Cache-Control"] = "private, max-age=86400"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"  # a photo can never run anything
        return response


# ---------- Forgot password ----------
@method_decorator(csrf_protect, name="dispatch")
class ForgotRequestView(APIView):
    """Step 1: send a 6-digit code to the user's email.

    The answer is ALWAYS the same, whether the username exists or not (and the limits below
    also count unknown usernames), so nobody can use this to find out who has an account."""

    authentication_classes = []
    permission_classes = [AllowAny, NotInDemo]  # no emails are sent from the demo

    def post(self, request):
        data = ForgotRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        username = data.validated_data["username"].strip().lower()

        if not (throttle.allow("otp-user", username, OTP_REQUESTS_PER_USERNAME, OTP_WINDOW_SECONDS)
                and throttle.allow("otp-ip", throttle.client_ip(request), OTP_REQUESTS_PER_IP, OTP_WINDOW_SECONDS)):
            return error("Too many requests. Try again after 15 minutes.", status.HTTP_429_TOO_MANY_REQUESTS)

        user = User.objects.filter(username=username, is_active=True).exclude(email="").first()
        if user:
            otp.send_code(user)
        return Response({"detail": "If this username is registered, a 6-digit code has been sent to its email."})


@method_decorator(csrf_protect, name="dispatch")
class ForgotVerifyView(APIView):
    """Step 2: check the code and set the new password."""

    authentication_classes = []
    permission_classes = [AllowAny, NotInDemo]
    WRONG_CODE = "That code is wrong or has expired. If it keeps failing, ask for a new code."

    def post(self, request):
        data = ForgotVerifySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        username = data.validated_data["username"].strip().lower()
        if (not throttle.allow("otp-verify-ip", throttle.client_ip(request), OTP_VERIFY_PER_IP, OTP_WINDOW_SECONDS)
                or throttle.is_locked("otp-verify-user", username)):
            return error("Too many tries. Wait an hour and try again, or ask the Owner for a temporary password.",
                         status.HTTP_429_TOO_MANY_REQUESTS)
        user = User.objects.filter(username=username, is_active=True).first()

        # One message for every kind of failure (unknown user, wrong, expired, used up).
        if user is None or not otp.check_code(user, data.validated_data["code"]):
            # Counted for every username, real or not, so the answer never shows which usernames exist.
            throttle.record_failure("otp-verify-user", username, OTP_VERIFY_WRONG_PER_USERNAME, OTP_VERIFY_LOCK_SECONDS)
            return error(self.WRONG_CODE)
        throttle.clear("otp-verify-user", username)

        # The serializer already checked the general password rules BEFORE the code was used.
        # This last check adds the "too similar to your own name/username" rule, which needs the user.
        new_password = data.validated_data["new_password"]
        try:
            password_validation.validate_password(new_password, user)
        except DjangoValidationError as exc:
            return error(exc.messages[0] + " Ask for a new code and try again.")
        user.set_password(new_password)
        user.must_change_password = False
        user.save()
        log_activity(user, Action.PASSWORD_CHANGED, f"{user.name} reset their password with an email code")
        return Response({"detail": "Password changed. Log in with your new password."})
