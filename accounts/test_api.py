"""Tests for the accounts API: login, first login, forgot password, profile, users management."""
import io
import re
import shutil
import tempfile
from datetime import timedelta

from django.contrib.sessions.models import Session
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from config.session_timeout import session_idle_seconds
from core.models import ActivityLog

from .models import PasswordResetOTP, User

PASSWORD = "Strong#123"


def make_user(username="staff1", role=User.Role.RECEPTIONIST, **extra):
    data = dict(name=username.title(), email=f"{username}@example.com", phone="0000000001", role=role)
    data.update(extra)
    return User.objects.create_user(username=username, password=PASSWORD, **data)


def make_owner(username="owner", **extra):
    return make_user(username, role=User.Role.OWNER, **extra)


def logged_in(user, password=PASSWORD):
    client = APIClient()
    assert client.login(username=user.username, password=password)
    return client


def actions():
    return list(ActivityLog.objects.order_by("id").values_list("action", flat=True))


class ApiTestCase(TestCase):
    def setUp(self):
        cache.clear()  # login/OTP counters live in the cache


class LoginTests(ApiTestCase):
    def test_login_ok_returns_user_and_logs(self):
        user = make_user()
        response = APIClient().post("/api/auth/login/", {"username": " Staff1 ", "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["username"], "staff1")
        self.assertEqual(response.data["user"]["role"], "Receptionist")
        self.assertEqual(response.data["user"]["id"], str(user.pk))
        user.refresh_from_db()
        self.assertIsNotNone(user.last_login)
        self.assertEqual(actions(), ["Logged in"])

    def test_session_is_created_so_me_works(self):
        make_user()
        client = APIClient()
        client.post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json")
        self.assertEqual(client.get("/api/auth/me/").data["user"]["username"], "staff1")

    def test_wrong_password_and_unknown_user_give_the_same_answer(self):
        make_user()
        a = APIClient().post("/api/auth/login/", {"username": "staff1", "password": "nope"}, format="json")
        b = APIClient().post("/api/auth/login/", {"username": "ghost", "password": "nope"}, format="json")
        self.assertEqual((a.status_code, a.data), (b.status_code, b.data))
        self.assertEqual(a.status_code, 400)

    def test_empty_fields(self):
        response = APIClient().post("/api/auth/login/", {"username": "", "password": ""}, format="json")
        self.assertEqual(response.data["detail"], "Enter your username and password.")

    def test_deactivated_user_cannot_log_in(self):
        make_user(is_active=False)
        right = APIClient().post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json")
        self.assertEqual(right.status_code, 403)
        self.assertIn("deactivated", right.data["detail"])
        wrong = APIClient().post("/api/auth/login/", {"username": "staff1", "password": "bad"}, format="json")
        self.assertEqual(wrong.status_code, 400)  # does not reveal that the account exists

    def test_locked_for_15_minutes_after_5_wrong_tries(self):
        make_user()
        client = APIClient()
        for _ in range(5):
            self.assertEqual(client.post("/api/auth/login/", {"username": "staff1", "password": "bad"}, format="json").status_code, 400)
        # Now even the right password is refused.
        locked = client.post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json")
        self.assertEqual(locked.status_code, 429)
        self.assertIn("15 minutes", locked.data["detail"])

    def test_lock_also_applies_to_unknown_usernames(self):
        client = APIClient()
        for _ in range(5):
            client.post("/api/auth/login/", {"username": "ghost", "password": "bad"}, format="json")
        self.assertEqual(client.post("/api/auth/login/", {"username": "ghost", "password": "bad"}, format="json").status_code, 429)

    def test_good_login_resets_the_failure_count(self):
        make_user()
        client = APIClient()
        for _ in range(4):
            client.post("/api/auth/login/", {"username": "staff1", "password": "bad"}, format="json")
        self.assertEqual(client.post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json").status_code, 200)
        for _ in range(4):
            client.post("/api/auth/login/", {"username": "staff1", "password": "bad"}, format="json")
        self.assertEqual(client.post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json").status_code, 200)

    def test_login_needs_the_csrf_token(self):
        make_user()
        client = APIClient(enforce_csrf_checks=True)
        response = client.post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_logout_logs_and_ends_the_session(self):
        client = logged_in(make_user())
        self.assertEqual(client.post("/api/auth/logout/").status_code, 200)
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(actions(), ["Logged out"])

    def test_change_requires_csrf_when_logged_in(self):
        make_user()
        client = APIClient(enforce_csrf_checks=True)
        client.login(username="staff1", password=PASSWORD)
        response = client.patch("/api/auth/me/", {"name": "X", "phone": "0000000001", "email": "m@example.com"}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_idle_timeout_setting_is_used_for_the_session_and_restarts_on_every_request(self):
        from django.conf import settings

        self.assertEqual(settings.SESSION_COOKIE_AGE, settings.SESSION_IDLE_SECONDS)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.assertGreaterEqual(settings.SESSION_IDLE_SECONDS, 60)


@override_settings(SESSION_COOKIE_AGE=3600)
class IdleTimeoutTests(ApiTestCase):
    """Owner and Receptionist are logged out after an hour without any request, but not while they keep working."""

    def session_row(self, client):
        return Session.objects.get(session_key=client.session.session_key)

    def check(self, user):
        client = logged_in(user)
        row = self.session_row(client)
        # Pretend the last request was a while ago: the session would end in 5 minutes.
        Session.objects.filter(pk=row.pk).update(expire_date=timezone.now() + timedelta(minutes=5))
        self.assertEqual(client.get("/api/auth/me/").status_code, 200)  # still working: logged in ...
        renewed = Session.objects.get(pk=row.pk).expire_date
        self.assertAlmostEqual((renewed - timezone.now()).total_seconds(), 3600, delta=60)  # ... and the timer started again
        Session.objects.filter(pk=row.pk).update(expire_date=timezone.now() - timedelta(seconds=1))  # idle for the full hour
        response = client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 401)  # the screen shows "Session expired" on this

    def test_receptionist_session_is_renewed_then_expires(self):
        self.check(make_user("staff1"))

    def test_owner_session_is_renewed_then_expires(self):
        self.check(make_owner())

    def test_an_expired_session_cannot_call_any_api(self):
        client = logged_in(make_user("staff2"))
        Session.objects.filter(pk=self.session_row(client).pk).update(expire_date=timezone.now() - timedelta(seconds=1))
        for path in ("/api/auth/me/", "/api/stock/", "/api/bills/"):
            self.assertEqual(client.get(path).status_code, 401, path)


class SessionIdleSecondsSettingTests(TestCase):
    def test_default_is_one_hour(self):
        self.assertEqual(session_idle_seconds(None), 3600)
        self.assertEqual(session_idle_seconds(""), 3600)
        self.assertEqual(session_idle_seconds("   "), 3600)

    def test_value_from_env_is_used(self):
        self.assertEqual(session_idle_seconds("1800"), 1800)
        self.assertEqual(session_idle_seconds(" 7200 "), 7200)
        self.assertEqual(session_idle_seconds("60"), 60)

    def test_nonsense_is_refused_with_a_clear_message(self):
        for bad in ("abc", "1.5", "-5", "0", "59"):
            with self.assertRaises(ImproperlyConfigured, msg=bad) as caught:
                session_idle_seconds(bad)
            self.assertIn("SESSION_IDLE_SECONDS", str(caught.exception))


class FirstLoginTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user(must_change_password=True)
        self.client = logged_in(self.user)

    def test_login_reports_that_a_new_password_is_needed(self):
        response = APIClient().post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json")
        self.assertTrue(response.data["user"]["mustChange"])

    def test_everything_else_is_blocked_until_password_is_set(self):
        owner = make_owner(must_change_password=True)
        owner_client = logged_in(owner)
        self.assertEqual(owner_client.get("/api/users/").status_code, 403)
        self.assertEqual(self.client.patch("/api/auth/me/", {}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/auth/change-password/", {}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)  # the screen needs this

    def test_set_password(self):
        response = self.client.post("/api/auth/set-password/", {"new_password": "Mine@2026x"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["user"]["mustChange"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Mine@2026x"))
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)  # still logged in
        self.assertIn("Password changed", actions())

    def test_weak_passwords_are_rejected(self):
        for password, message in (("short1@", "short"), ("NoNumber@@", "number"), ("NoSymbol1234", "symbol")):
            response = self.client.post("/api/auth/set-password/", {"new_password": password}, format="json")
            self.assertEqual(response.status_code, 400, password)
            self.assertIn(message, response.data["detail"].lower())
        self.user.refresh_from_db()
        self.assertTrue(self.user.must_change_password)

    def test_cannot_use_set_password_after_the_first_time(self):
        self.client.post("/api/auth/set-password/", {"new_password": "Mine@2026x"}, format="json")
        again = self.client.post("/api/auth/set-password/", {"new_password": "Other@2026x"}, format="json")
        self.assertEqual(again.status_code, 400)


class ProfileTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.client = logged_in(self.user)

    def test_edit_own_details(self):
        response = self.client.patch(
            "/api/auth/me/", {"name": "Staff1 K", "phone": "+91 00000-00002", "email": "NEW@Example.com", "current_password": PASSWORD},
            format="json")
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual((self.user.name, self.user.phone, self.user.email), ("Staff1 K", "0000000002", "new@example.com"))
        self.assertEqual(actions(), ["Profile updated"])

    def test_role_and_username_cannot_be_changed_here(self):
        self.client.patch("/api/auth/me/", {"name": "M", "phone": "0000000001", "email": "m@example.com",
                                            "role": "Owner", "username": "boss"}, format="json")
        self.user.refresh_from_db()
        self.assertEqual((self.user.role, self.user.username), ("receptionist", "staff1"))

    def test_validation(self):
        base = {"name": "M", "phone": "0000000001", "email": "m@example.com"}
        cases = [
            ({"email": ""}, "valid email"), ({"email": "nope"}, "valid email"),
            ({"phone": "12345"}, "10-digit"), ({"phone": "98765abcde"}, "10-digit"), ({"name": ""}, "full name"),
        ]
        for change, message in cases:
            response = self.client.patch("/api/auth/me/", {**base, **change}, format="json")
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(message, response.data["detail"])

    def test_email_must_be_unique(self):
        make_user("staff2")
        response = self.client.patch("/api/auth/me/", {"name": "M", "phone": "0000000001", "email": "Staff2@example.com"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "This email is already used.")

    def test_keeping_my_own_email_is_fine(self):
        response = self.client.patch("/api/auth/me/", {"name": "M", "phone": "0000000001", "email": "staff1@example.com"}, format="json")
        self.assertEqual(response.status_code, 200)

    def test_change_password(self):
        bad = self.client.post("/api/auth/change-password/", {"current_password": "wrong", "new_password": "Mine@2026x"}, format="json")
        self.assertEqual(bad.data["detail"], "Your current password is wrong.")
        same = self.client.post("/api/auth/change-password/", {"current_password": PASSWORD, "new_password": PASSWORD}, format="json")
        self.assertIn("different", same.data["detail"])
        ok = self.client.post("/api/auth/change-password/", {"current_password": PASSWORD, "new_password": "Mine@2026x"}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)  # session survives
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "staff1", "password": "Mine@2026x"}, format="json").status_code, 200)


def png_bytes(size=(20, 20)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "teal").save(buffer, "PNG")
    return buffer.getvalue()


class PhotoTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media)
        self.override.enable()
        self.user = make_user()
        self.client = logged_in(self.user)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def upload(self, data, name="me.png", client=None):
        return (client or self.client).post("/api/auth/me/photo/", {"photo": SimpleUploadedFile(name, data)}, format="multipart")

    def test_upload_view_and_remove(self):
        response = self.upload(png_bytes())
        self.assertEqual(response.status_code, 200)
        url = response.data["user"]["photo"]
        self.assertTrue(url.startswith(f"/api/users/{self.user.pk}/photo/"))
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.delete("/api/auth/me/photo/").data["user"]["photo"], "")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(actions(), ["Photo changed", "Photo changed"])

    def test_photo_is_only_for_logged_in_users(self):
        self.upload(png_bytes())
        self.assertEqual(APIClient().get(f"/api/users/{self.user.pk}/photo/").status_code, 401)

    def test_bad_files_are_rejected(self):
        self.assertEqual(self.upload(b"just text, not a picture").status_code, 400)
        big = png_bytes((1500, 1500)) + b"\0" * 1_500_000
        self.assertIn("1.5 MB", self.upload(big).data["detail"])
        self.assertEqual(self.client.post("/api/auth/me/photo/", {}, format="multipart").status_code, 400)

    def test_replacing_a_photo_removes_the_old_file(self):
        import os

        self.upload(png_bytes())
        self.upload(png_bytes((30, 30)))
        self.assertEqual(len(os.listdir(os.path.join(self.media, "profile_photos"))), 1)  # only the new one

    def test_each_upload_gets_a_new_photo_url_so_browsers_do_not_show_the_old_one(self):
        import os

        first = self.upload(png_bytes()).data["user"]["photo"]
        second = self.upload(png_bytes((30, 30))).data["user"]["photo"]  # same user, same format
        self.assertNotEqual(first, second)
        self.assertEqual(first.split("?")[0], second.split("?")[0])  # same address, only ?v= differs
        self.assertNotEqual(first.split("?v=")[1], second.split("?v=")[1])
        self.assertEqual(len(os.listdir(os.path.join(self.media, "profile_photos"))), 1)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ForgotPasswordTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user()

    def ask(self, username="staff1"):
        return APIClient().post("/api/auth/forgot/request/", {"username": username}, format="json")

    def verify(self, code, password="Fresh@2026x", username="staff1"):
        return APIClient().post("/api/auth/forgot/verify/", {"username": username, "code": code, "new_password": password}, format="json")

    def last_code(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def test_code_is_emailed_to_the_saved_email(self):
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["staff1@example.com"])
        self.assertRegex(mail.outbox[0].body, r"\b\d{6}\b")

    def test_answer_is_the_same_for_unknown_users_and_no_email_is_sent(self):
        known, unknown = self.ask("staff1"), self.ask("ghost")
        self.assertEqual((known.status_code, known.data), (unknown.status_code, unknown.data))
        self.assertEqual(len(mail.outbox), 1)  # only the real user got an email

    def test_deactivated_users_get_no_code_but_the_same_answer(self):
        self.user.is_active = False
        self.user.save()
        response = self.ask()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_code_is_stored_hashed(self):
        self.ask()
        self.assertNotIn(self.last_code(), PasswordResetOTP.objects.get().code_hash)

    def test_reset_password_with_the_code(self):
        self.ask()
        response = self.verify(self.last_code())
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Fresh@2026x"))
        self.assertFalse(self.user.must_change_password)
        self.assertEqual(actions(), ["Password changed"])

    def test_code_works_only_once(self):
        self.ask()
        code = self.last_code()
        self.assertEqual(self.verify(code).status_code, 200)
        self.assertEqual(self.verify(code, "Another@2026x").status_code, 400)

    def test_wrong_code(self):
        self.ask()
        response = self.verify("000000" if self.last_code() != "000000" else "111111")
        self.assertEqual(response.status_code, 400)
        self.assertIn("wrong or has expired", response.data["detail"])

    def test_code_is_blocked_after_5_wrong_tries_even_if_correct_later(self):
        self.ask()
        code = self.last_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.assertEqual(self.verify(wrong).status_code, 400)
        late = self.verify(code)
        self.assertEqual(late.status_code, 400)
        self.assertEqual(late.data["detail"], self.verify(wrong).data["detail"])  # same message, nothing revealed
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_code_expires_after_10_minutes(self):
        self.ask()
        PasswordResetOTP.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.verify(self.last_code()).status_code, 400)

    def test_new_code_replaces_the_old_one(self):
        self.ask()
        first = self.last_code()
        self.ask()
        second = self.last_code()
        if first != second:
            self.assertEqual(self.verify(first).status_code, 400)
        self.assertEqual(self.verify(second).status_code, 200)

    def test_unknown_user_gets_the_same_error_as_a_wrong_code(self):
        self.ask()
        known = self.verify("000000" if self.last_code() != "000000" else "111111")
        unknown = self.verify("123456", username="ghost")
        self.assertEqual((known.status_code, known.data), (unknown.status_code, unknown.data))

    def test_weak_new_password_is_rejected_without_using_the_code(self):
        self.ask()
        code = self.last_code()
        self.assertEqual(self.verify(code, "weak").status_code, 400)
        self.assertEqual(self.verify(code, "Fresh@2026x").status_code, 200)  # the code is still good

    def test_bad_code_format(self):
        self.assertEqual(self.verify("12ab56").status_code, 400)
        self.assertEqual(self.verify("123").status_code, 400)

    def test_requests_are_rate_limited_for_every_username(self):
        for _ in range(3):
            self.assertEqual(self.ask("staff1").status_code, 200)
        self.assertEqual(self.ask("staff1").status_code, 429)
        for _ in range(3):
            self.assertEqual(self.ask("ghost").status_code, 200)
        self.assertEqual(self.ask("ghost").status_code, 429)  # unknown users are limited the same way

    def test_reset_works_for_the_owner_too(self):
        owner = make_owner()
        APIClient().post("/api/auth/forgot/request/", {"username": "owner"}, format="json")
        self.assertEqual(mail.outbox[-1].to, [owner.email])


class UsersApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.owner = make_owner()
        self.staff = make_user("staff1")
        self.client = logged_in(self.owner)

    def payload(self, **change):
        data = dict(name="Staff2 Kaur", username="Staff2", email="Staff2@Example.com", phone="00000 00003",
                    role="Receptionist", temp_password="Temp@2026x")
        data.update(change)
        return data

    def test_list(self):
        response = self.client.get("/api/users/")
        self.assertEqual([u["username"] for u in response.data["users"]], ["owner", "staff1"])
        self.assertEqual(set(response.data["users"][0]), {"id", "name", "username", "role", "phone", "email", "active", "last", "photo", "mustChange", "canSeeBuy"})

    def test_list_includes_deactivated_users(self):
        self.staff.is_active = False
        self.staff.save()
        self.assertEqual(len(self.client.get("/api/users/").data["users"]), 2)

    def test_create_user(self):
        response = self.client.post("/api/users/", self.payload(), format="json")
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="staff2")
        self.assertEqual((user.email, user.phone, user.role, user.is_active), ("staff2@example.com", "0000000003", "receptionist", True))
        self.assertTrue(user.must_change_password)
        self.assertTrue(user.check_password("Temp@2026x"))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Receptionist"])
        self.assertEqual(actions(), ["User added"])

    def test_new_user_logs_in_and_must_set_own_password(self):
        self.client.post("/api/users/", self.payload(), format="json")
        client = APIClient()
        response = client.post("/api/auth/login/", {"username": "staff2", "password": "Temp@2026x"}, format="json")
        self.assertTrue(response.data["user"]["mustChange"])
        self.assertEqual(client.get("/api/users/").status_code, 403)
        client.post("/api/auth/set-password/", {"new_password": "Mine@2026x"}, format="json")
        self.assertEqual(client.get("/api/auth/me/").data["user"]["mustChange"], False)

    def test_create_owner_role(self):
        self.client.post("/api/users/", self.payload(role="Owner"), format="json")
        self.assertEqual(User.objects.get(username="staff2").role, "owner")

    def test_create_validation(self):
        cases = [
            ({"username": "ab"}, "at least 3"), ({"username": "has space"}, "no spaces"), ({"username": "staff1"}, "taken"),
            ({"username": "STAFF1"}, "taken"), ({"email": "staff1@example.com"}, "already used"),
            ({"email": ""}, "valid email"), ({"phone": "123"}, "10-digit"), ({"name": ""}, "full name"),
            ({"role": "Doctor"}, "Owner or Receptionist"), ({"temp_password": "short1@"}, "short"),
            ({"temp_password": "nonumber@@@"}, "number"), ({"temp_password": ""}, "temporary password"),
        ]
        for change, message in cases:
            response = self.client.post("/api/users/", self.payload(**change), format="json")
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(message, response.data["detail"], change)
        self.assertEqual(User.objects.count(), 2)

    def test_edit_user_and_role_change_is_logged_as_warning(self):
        response = self.client.patch(f"/api/users/{self.staff.pk}/", {"name": "Staff1 K", "email": "mk@example.com", "phone": "9000000000", "role": "Owner"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.staff.refresh_from_db()
        self.assertEqual((self.staff.name, self.staff.role, self.staff.is_staff), ("Staff1 K", "owner", True))
        entry = ActivityLog.objects.get(action="Role changed")
        self.assertEqual((entry.warn, entry.detail), (True, "Staff1 K: Receptionist → Owner"))
        # The email is where the password reset code goes, so changing it is logged and highlighted too.
        email_entry = ActivityLog.objects.get(action="Profile updated")
        self.assertTrue(email_entry.warn)
        self.assertIn("to mk@example.com", email_entry.detail)
        self.assertEqual(ActivityLog.objects.count(), 2)

    def test_username_cannot_be_changed(self):
        self.client.patch(f"/api/users/{self.staff.pk}/", {"name": "M", "email": "m@example.com", "phone": "9000000000", "role": "Receptionist", "username": "hacker"}, format="json")
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.username, "staff1")

    def test_deactivate_blocks_login_and_activate_restores_it(self):
        staff_client = logged_in(self.staff)
        response = self.client.post(f"/api/users/{self.staff.pk}/set-active/", {"active": False}, format="json")
        self.assertFalse(response.data["user"]["active"])
        self.assertEqual(staff_client.get("/api/auth/me/").status_code, 401)  # open sessions end at once
        blocked = APIClient().post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json")
        self.assertEqual(blocked.status_code, 403)
        self.client.post(f"/api/users/{self.staff.pk}/set-active/", {"active": True}, format="json")
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json").status_code, 200)
        warns = list(ActivityLog.objects.filter(action__in=["User deactivated", "User activated"]).order_by("id").values_list("action", "warn"))
        self.assertEqual(warns, [("User deactivated", True), ("User activated", False)])

    def test_deactivated_user_history_stays(self):
        from core.activity import log_activity

        log_activity(self.staff, "Bill created", "Bill #1001")
        self.client.post(f"/api/users/{self.staff.pk}/set-active/", {"active": False}, format="json")
        self.assertTrue(ActivityLog.objects.filter(user_name="Staff1", action="Bill created").exists())

    def test_reset_password(self):
        staff_client = logged_in(self.staff)
        response = self.client.post(f"/api/users/{self.staff.pk}/reset-password/", {"temp_password": "Temp@2026x"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.must_change_password)
        self.assertEqual(staff_client.get("/api/auth/me/").status_code, 401)  # old session ended
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "staff1", "password": PASSWORD}, format="json").status_code, 400)
        login = APIClient().post("/api/auth/login/", {"username": "staff1", "password": "Temp@2026x"}, format="json")
        self.assertTrue(login.data["user"]["mustChange"])
        entry = ActivityLog.objects.get(action="Password reset")
        self.assertTrue(entry.warn)

    def test_reset_password_rejects_weak_temporary_password(self):
        self.assertEqual(self.client.post(f"/api/users/{self.staff.pk}/reset-password/", {"temp_password": "weak"}, format="json").status_code, 400)

    def test_owner_cannot_manage_their_own_account_here(self):
        me = self.owner.pk
        for method, url, body in (
            ("patch", f"/api/users/{me}/", {"name": "X", "email": "x@example.com", "phone": "9000000000", "role": "Receptionist"}),
            ("post", f"/api/users/{me}/set-active/", {"active": False}),
            ("post", f"/api/users/{me}/reset-password/", {"temp_password": "Temp@2026x"}),
        ):
            response = getattr(self.client, method)(url, body, format="json")
            self.assertEqual(response.status_code, 400, url)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active and self.owner.is_owner)

    def test_unknown_user_is_404(self):
        self.assertEqual(self.client.post("/api/users/9999/set-active/", {"active": False}, format="json").status_code, 404)


class RolePermissionTests(ApiTestCase):
    """Every endpoint: not logged in -> 401, wrong role -> 403, right role -> works."""

    def setUp(self):
        super().setUp()
        self.owner = make_owner()
        self.staff = make_user("staff1")
        self.other = make_user("staff2")

    def endpoints(self):
        o, s = self.owner.pk, self.other.pk
        edit = {"name": "N", "email": "n@example.com", "phone": "9000000000", "role": "Receptionist"}
        profile = {"name": "N", "phone": "9000000000", "email": "n@example.com", "current_password": PASSWORD}
        # (method, url, body, who may call it: "owner" or "staff" = any logged-in user)
        return [
            ("get", "/api/users/", None, "owner"),
            ("post", "/api/users/", {"name": "New", "username": "newbie", "email": "new@example.com", "phone": "9000000001", "role": "Receptionist", "temp_password": "Temp@2026x"}, "owner"),
            ("patch", f"/api/users/{s}/", edit, "owner"),
            ("post", f"/api/users/{s}/set-active/", {"active": True}, "owner"),
            ("post", f"/api/users/{s}/reset-password/", {"temp_password": "Temp@2026x"}, "owner"),
            ("get", "/api/auth/me/", None, "staff"),
            ("patch", "/api/auth/me/", profile, "staff"),
            ("post", "/api/auth/change-password/", {"current_password": PASSWORD, "new_password": "Mine@2026x"}, "staff"),
            ("delete", "/api/auth/me/photo/", None, "staff"),
            ("get", f"/api/users/{o}/photo/", None, "staff-404"),
            ("post", "/api/auth/logout/", None, "staff"),
        ]

    def test_not_logged_in_gets_401_everywhere(self):
        for method, url, body, _ in self.endpoints():
            response = getattr(APIClient(), method)(url, body, format="json")
            self.assertEqual(response.status_code, 401, f"{method} {url}")

    def test_receptionist_gets_403_on_owner_endpoints(self):
        for method, url, body, who in self.endpoints():
            if who != "owner":
                continue
            client = APIClient()
            client.force_login(self.staff)
            response = getattr(client, method)(url, body, format="json")
            self.assertEqual(response.status_code, 403, f"{method} {url}")

    def test_owner_can_use_owner_endpoints(self):
        for method, url, body, who in self.endpoints():
            if who != "owner":
                continue
            client = APIClient()
            client.force_login(self.owner)
            response = getattr(client, method)(url, body, format="json")
            self.assertIn(response.status_code, (200, 201), f"{method} {url} -> {response.status_code}")

    def test_receptionist_can_use_shared_endpoints(self):
        for method, url, body, who in self.endpoints():
            if who == "owner":
                continue
            self.staff.refresh_from_db()  # an earlier call may have changed the password
            client = APIClient()
            client.force_login(self.staff)
            response = getattr(client, method)(url, body, format="json")
            expected = (404,) if who == "staff-404" else (200,)
            self.assertIn(response.status_code, expected, f"{method} {url} -> {response.status_code}")

    def test_login_and_forgot_are_open_to_everyone(self):
        for url in ("/api/auth/login/", "/api/auth/forgot/request/", "/api/auth/forgot/verify/"):
            response = APIClient().post(url, {}, format="json")
            self.assertEqual(response.status_code, 400, url)  # reached the view (empty form), not 401/403
        self.assertEqual(APIClient().get("/api/public/").status_code, 200)


class PageTests(ApiTestCase):
    def test_public_info_has_store_name_and_theme_only(self):
        response = APIClient().get("/api/public/")
        self.assertEqual(set(response.data), {"storeName", "theme"})

    def test_home_page_loads_and_sets_the_csrf_cookie(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", response.cookies)
        self.assertContains(response, "js/app.js")
