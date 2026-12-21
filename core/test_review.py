"""Tests for the problems found in the final review: lockout timing, the admin site, first passwords,
email changes, prices and sizes the database cannot hold, and "saved twice at the same moment"."""
import datetime
import os
import subprocess
import sys
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from core import throttle
from core.models import ActivityLog
from inventory import importer
from inventory.models import Batch, Dealer, Medicine, Purchase

HEAD = ["Medicine name", "Company", "Type", "Price", "Low limit", "Dealer", "Batch no", "Expiry", "Qty", "Buy price"]


def make_user(username, role, **extra):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role, **extra)


def logged_in(user):
    client = APIClient()
    client.force_login(user)
    return client


class LockoutWindowTests(TestCase):
    def setUp(self):
        cache.clear()

    def seconds_left(self, key):
        with connection.cursor() as cursor:
            cursor.execute("SELECT expires FROM django_cache WHERE cache_key = %s", [cache.make_key(key)])
            expires = cursor.fetchone()[0]
        if isinstance(expires, str):
            expires = datetime.datetime.fromisoformat(expires)
        if timezone.is_naive(expires):
            expires = expires.replace(tzinfo=datetime.timezone.utc)
        return (expires - timezone.now()).total_seconds()

    def test_the_wrong_password_counter_lives_for_the_full_15_minutes(self):
        # It used to drop to 5 minutes after the second wrong try, so slow guessing was never locked out.
        for _ in range(3):
            throttle.record_failure("login", "someone|203.0.113.4", 5, 900)
        self.assertGreater(self.seconds_left(throttle._key("fail", "login", "someone|203.0.113.4")), 800)

    def test_the_forgot_password_limit_lasts_15_minutes_too(self):
        for _ in range(3):
            self.assertTrue(throttle.allow("otp-user", "someone", 3, 900))
        self.assertFalse(throttle.allow("otp-user", "someone", 3, 900))
        self.assertGreater(self.seconds_left(throttle._key("hit", "otp-user", "someone")), 800)

    def test_a_new_window_starts_only_after_the_old_one_is_over(self):
        start = time.time()  # the real time, so the cache's own expiry dates stay sensible
        self.assertEqual(throttle.record_failure("login", "x", 5, 900), 1)
        with mock.patch("core.throttle.time.time", return_value=start + 600):
            self.assertEqual(throttle.record_failure("login", "x", 5, 900), 2)  # 10 minutes later: same window
        with mock.patch("core.throttle.time.time", return_value=start + 902):
            self.assertEqual(throttle.record_failure("login", "x", 5, 900), 1)  # after 15 minutes: fresh start

    def test_five_wrong_tries_still_lock_and_a_good_login_clears_the_count(self):
        user = make_user("owner", User.Role.OWNER)
        client = APIClient()
        for _ in range(4):
            client.post("/api/auth/login/", {"username": "owner", "password": "Wrong#1234"}, format="json")
        self.assertEqual(client.post("/api/auth/login/", {"username": "owner", "password": "Strong#123"}, format="json").status_code, 200)
        for _ in range(5):
            client.post("/api/auth/login/", {"username": "owner", "password": "Wrong#1234"}, format="json")
        locked = client.post("/api/auth/login/", {"username": "owner", "password": "Strong#123"}, format="json")
        self.assertEqual(locked.status_code, 429)
        self.assertTrue(user.is_active)

    def test_lockouts_are_not_thrown_away_when_many_usernames_are_tried(self):
        self.assertGreaterEqual(settings.CACHES["default"]["OPTIONS"]["MAX_ENTRIES"], 10_000)


class AdminSiteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.medicine = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))

    def test_the_admin_has_no_password_form_of_its_own(self):
        # Its login page would let someone guess passwords with no lockout. It now sends people to the app's login.
        client = Client()
        page = client.get("/admin/login/")
        self.assertEqual(page.status_code, 302)
        self.assertTrue(page["Location"].startswith("/?next="))
        posted = client.post("/admin/login/", {"username": "owner", "password": "Strong#123"})
        self.assertEqual(posted.status_code, 302)
        self.assertNotIn("_auth_user_id", client.session)
        self.assertEqual(client.get("/admin/").status_code, 302)

    def test_a_logged_in_owner_gets_in_and_a_receptionist_does_not(self):
        owner = Client()
        owner.force_login(self.owner)
        self.assertEqual(owner.get("/admin/").status_code, 200)
        self.assertEqual(owner.get("/admin/accounts/user/").status_code, 200)
        staff = Client()
        staff.force_login(self.staff)
        self.assertEqual(staff.get("/admin/").status_code, 302)
        self.assertEqual(staff.get("/admin/login/").status_code, 302)

    def test_nothing_can_be_added_changed_or_deleted_in_the_admin(self):
        # A change here would skip the app's rules and would not be in the Activity Log.
        owner = Client()
        owner.force_login(self.owner)
        for url in ("/admin/accounts/user/add/", "/admin/inventory/medicine/add/", "/admin/inventory/dealer/add/",
                    f"/admin/accounts/user/{self.staff.pk}/delete/", f"/admin/inventory/medicine/{self.medicine.pk}/delete/",
                    f"/admin/accounts/user/{self.staff.pk}/password/"):
            self.assertEqual(owner.get(url).status_code, 403, url)
        self.assertEqual(owner.get(f"/admin/inventory/medicine/{self.medicine.pk}/change/").status_code, 200)  # looking is fine
        changed = owner.post(f"/admin/inventory/medicine/{self.medicine.pk}/change/",
                             {"name": "Arnica 30", "company": "DemoCo", "type": "Other", "price": "1", "low_stock_limit": "10", "is_active": "on"})
        self.assertEqual(changed.status_code, 403)
        self.medicine.refresh_from_db()
        self.assertEqual(self.medicine.price, Decimal("50"))
        self.assertEqual(owner.post("/admin/core/storesettings/1/change/", {"store_name": "Hacked"}).status_code, 403)
        self.assertEqual(ActivityLog.objects.count(), 0)


class FirstPasswordTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("staff1", User.Role.RECEPTIONIST, must_change_password=True)
        self.client_ = logged_in(self.user)

    def test_the_temporary_password_cannot_be_kept_as_the_own_password(self):
        same = self.client_.post("/api/auth/set-password/", {"new_password": "Strong#123"}, format="json")
        self.assertEqual(same.status_code, 400)
        self.assertIn("different from the temporary one", same.data["detail"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.must_change_password)
        other = self.client_.post("/api/auth/set-password/", {"new_password": "MyOwn#4567"}, format="json")
        self.assertEqual(other.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)


class EmailChangeIsLoggedTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)

    def test_changing_my_own_email_is_a_highlighted_log_line(self):
        client = logged_in(self.staff)
        client.patch("/api/auth/me/", {"name": "Staff1", "phone": "0000000001", "email": "new@example.com",
                                       "current_password": "Strong#123"}, format="json")
        entry = ActivityLog.objects.get()
        self.assertTrue(entry.warn)
        self.assertIn("from staff1@example.com to new@example.com", entry.detail)

    def test_changing_only_my_phone_is_a_normal_log_line(self):
        client = logged_in(self.staff)
        client.patch("/api/auth/me/", {"name": "Staff1", "phone": "9000000001", "email": "staff1@example.com"}, format="json")
        self.assertFalse(ActivityLog.objects.get().warn)

    def test_the_owner_editing_someone_is_logged_even_without_a_role_change(self):
        client = logged_in(self.owner)
        body = {"name": "Staff1 K", "email": "staff1@example.com", "phone": "0000000001", "role": "Receptionist"}
        client.patch(f"/api/users/{self.staff.pk}/", body, format="json")
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.action, entry.warn, entry.user_name), ("Profile updated", False, "Owner"))
        client.patch(f"/api/users/{self.staff.pk}/", body, format="json")  # nothing changed: no new line
        self.assertEqual(ActivityLog.objects.count(), 1)


class SizesTheDatabaseCannotHoldTests(TestCase):
    """On PostgreSQL a value that does not fit its column is a server error. These must be plain messages instead."""

    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.client_ = logged_in(self.owner)
        self.dealer = Dealer.objects.create(name="Sample Agency")
        self.medicine = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        self.future = f"{timezone.localdate().year + 2}-03"

    def test_a_batch_number_longer_than_50_is_refused_when_an_order_is_received(self):
        today = timezone.localdate().isoformat()
        order = self.client_.post("/api/purchases/", {
            "dealerId": str(self.dealer.pk), "billNo": "ORD-1", "date": today, "status": "pending", "expected": today,
            "items": [{"medId": str(self.medicine.pk), "qty": 5, "buy": "10"}]}, format="json")
        self.assertEqual(order.status_code, 201, order.data)
        answer = self.client_.post(f"/api/purchases/{order.data['purchase']['id']}/receive/",
                                   {"items": [{"batch": "B" * 51, "exp": self.future}]}, format="json")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("too long", answer.data["detail"])
        self.assertEqual(Purchase.objects.get().status, "pending")
        self.assertEqual(Batch.objects.count(), 0)

    def test_a_huge_quantity_on_stock_in_is_refused(self):
        answer = self.client_.post("/api/purchases/", {
            "dealerId": str(self.dealer.pk), "billNo": "B-1", "date": timezone.localdate().isoformat(), "status": "received",
            "items": [{"medId": str(self.medicine.pk), "qty": 10 ** 10, "buy": "10", "batch": "X1", "exp": self.future}]}, format="json")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("too big", answer.data["detail"])

    def test_import_skips_rows_that_do_not_fit_and_keeps_the_good_ones(self):
        year = timezone.localdate().year + 2
        rows = [HEAD,
                ["N" * 151, "DemoCo", "Drops", "95", "10", "", "", "", "", ""],
                ["Good One", "C" * 101, "Drops", "95", "10", "", "", "", "", ""],
                ["Bryonia 30", "DemoCo", "Drops", "95", "10", "D" * 101, "", "", "", ""],
                ["Calendula Q", "DemoCo", "Drops", "95", "10", "", "B" * 51, f"03/{year}", "5", "10"],
                ["Free Thing", "DemoCo", "Drops", "0", "10", "", "", "", "", ""],
                ["Tiny Price", "DemoCo", "Drops", "0.004", "10", "", "", "", "", ""],
                ["Gold Dust", "DemoCo", "Drops", "999999999999", "10", "", "", "", "", ""],
                ["Big Limit", "DemoCo", "Drops", "95", "99999999999", "", "", "", "", ""],
                ["Big Cost", "DemoCo", "Drops", "95", "10", "", "K1", f"03/{year}", "5", "999999999999"],
                ["Thuja 200", "DemoCo", "Drops", "125", "8", "", "T1", f"08/{year}", "12", "80"]]
        result = importer.analyse(rows)
        self.assertEqual([line["name"] for line in result["rows"]], ["Thuja 200"])
        self.assertEqual([e["row"] for e in result["errs"]], [2, 3, 4, 5, 6, 7, 8, 9, 10])
        self.assertIn("too long", result["errs"][0]["msg"])
        self.assertIn("above 0", result["errs"][4]["msg"])
        saved = importer.commit(self.owner, rows, "f" * 300 + ".csv")
        self.assertEqual((saved["newMeds"], saved["batches"], saved["skipped"]), (1, 1, 9))
        self.assertLess(len(ActivityLog.objects.get().detail), 200)

    def test_a_csv_that_is_not_really_text_is_a_plain_message(self):
        with mock.patch("inventory.importer.csv.reader", side_effect=importer.csv.Error("line contains NUL")):
            with self.assertRaises(ValidationError) as caught:
                importer.read_rows(SimpleUploadedFile("bad.csv", b"a,b\n1,2\n"))
        self.assertIn("Could not read this CSV", caught.exception.messages[0])


class SavedTwiceAtTheSameMomentTests(TestCase):
    def test_the_database_rule_becomes_a_plain_message_not_a_server_error(self):
        client = logged_in(make_user("owner", User.Role.OWNER))
        with mock.patch.object(Dealer.objects, "create", side_effect=IntegrityError("duplicate key")):
            with self.assertLogs("core.api", level="WARNING"):
                answer = client.post("/api/dealers/", {"name": "Twin Agency"}, format="json")
        self.assertEqual(answer.status_code, 409)
        self.assertIn("Refresh the page", answer.data["detail"])


class TestsRunOnTheRealServerTests(TestCase):
    """DEPLOY.md asks for `python manage.py test` on the server, where .env has DEBUG=False and a secret admin address.
    Without this, every test request there was answered with a redirect to https and most tests failed."""

    def settings_for(self, command):
        code = ("import sys; sys.argv = ['manage.py', %r]; import os, django; "
                "os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'; from django.conf import settings; "
                "print(settings.SECURE_SSL_REDIRECT, settings.ADMIN_URL, settings.SESSION_COOKIE_SECURE)" % command)
        env = {**os.environ, "DEBUG": "False", "ADMIN_URL": "manage-7f3k9q/", "SECRET_KEY": "Qx7vLm2Zr9TkBw4HsNe8UcYd3FaJg6PoVi5RtXz1CbMn0KuEyAh-_Sq"}
        env.pop("SECURE_SSL_REDIRECT", None)
        result = subprocess.run([sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, timeout=120)
        return result.stdout.strip() or result.stderr

    def test_the_test_run_does_not_redirect_to_https_and_uses_the_plain_admin_address(self):
        self.assertEqual(self.settings_for("test"), "False admin/ True")

    def test_the_running_app_keeps_https_only_and_the_secret_admin_address(self):
        self.assertEqual(self.settings_for("runserver"), "True manage-7f3k9q/ True")
        self.assertEqual(self.settings_for("check"), "True manage-7f3k9q/ True")

class EmailChangeNeedsThePasswordTests(TestCase):
    """The reset code goes to the saved email, so changing it needs the current password."""

    def setUp(self):
        cache.clear()
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.client_ = logged_in(self.staff)
        self.body = {"name": "Staff1", "phone": "0000000001", "email": "new@example.com"}

    def patch(self, **extra):
        return self.client_.patch("/api/auth/me/", {**self.body, **extra}, format="json")

    def change_password(self, current):
        return self.client_.post("/api/auth/change-password/", {"current_password": current, "new_password": "Mine@2026x"}, format="json")

    def email(self):
        self.staff.refresh_from_db()
        return self.staff.email

    def test_without_the_password_the_email_is_not_changed(self):
        for extra in ({}, {"current_password": ""}):
            answer = self.patch(**extra)
            self.assertEqual(answer.status_code, 400)
            self.assertEqual(answer.data["detail"], "Enter your current password to change your email.")
        self.assertEqual(self.email(), "staff1@example.com")
        self.assertEqual(ActivityLog.objects.count(), 0)

    def test_a_wrong_password_does_not_change_it_either(self):
        answer = self.patch(current_password="Wrong#1234")
        self.assertEqual((answer.status_code, answer.data["detail"]), (400, "Your current password is wrong."))
        self.assertEqual(self.email(), "staff1@example.com")

    def test_with_the_right_password_it_changes_and_the_password_is_not_stored_or_sent_back(self):
        answer = self.patch(current_password="Strong#123")
        self.assertEqual(answer.status_code, 200, answer.data)
        self.assertEqual(self.email(), "new@example.com")
        self.assertEqual(answer.data["user"]["email"], "new@example.com")
        self.assertNotIn("Strong#123", str(answer.data))
        self.assertNotIn("Strong#123", ActivityLog.objects.get().detail)

    def test_name_and_phone_never_need_the_password(self):
        answer = self.patch(email="staff1@example.com", name="Staff1 K", phone="9000000001")
        self.assertEqual(answer.status_code, 200, answer.data)
        self.staff.refresh_from_db()
        self.assertEqual((self.staff.name, self.staff.phone), ("Staff1 K", "9000000001"))

    def test_the_same_email_in_other_capitals_is_not_a_change(self):
        self.assertEqual(self.patch(email="STAFF1@Example.com").status_code, 200)

    def test_five_wrong_passwords_lock_the_check_for_15_minutes_even_for_the_right_one(self):
        for _ in range(5):
            self.assertEqual(self.patch(current_password="Wrong#1234").status_code, 400)
        locked = self.patch(current_password="Strong#123")
        self.assertEqual(locked.status_code, 429)
        self.assertIn("Try again after 15 minutes", locked.data["detail"])
        self.assertEqual(self.email(), "staff1@example.com")
        self.assertEqual(self.patch(email="staff1@example.com", name="Still Fine").status_code, 200)  # other edits are not blocked

    def test_the_lock_is_shared_with_change_password_and_a_right_password_clears_the_count(self):
        for _ in range(3):
            self.patch(current_password="Wrong#1234")
        for _ in range(2):
            self.change_password("Wrong#1234")
        self.assertEqual(self.change_password("Strong#123").status_code, 429)  # 3 + 2 wrong tries in all
        cache.clear()
        for _ in range(4):
            self.patch(current_password="Wrong#1234")
        self.assertEqual(self.patch(current_password="Strong#123").status_code, 200)  # a right one clears the count
        for _ in range(4):
            self.change_password("Wrong#1234")
        self.assertEqual(self.change_password("Strong#123").status_code, 200)

    def test_the_lock_is_per_user(self):
        other = make_user("staff2", User.Role.RECEPTIONIST)
        for _ in range(5):
            self.patch(current_password="Wrong#1234")
        answer = logged_in(other).patch("/api/auth/me/", {"name": "Staff2", "phone": "0000000001", "email": "s2@example.com",
                                                          "current_password": "Strong#123"}, format="json")
        self.assertEqual(answer.status_code, 200)

    def test_the_demo_still_never_changes_emails(self):
        from django.test import override_settings

        with override_settings(DEMO_MODE=True):
            answer = self.patch(current_password="Strong#123")
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(self.email(), "staff1@example.com")

    def test_the_owner_can_still_change_someone_elses_email_without_a_password(self):
        owner = make_user("owner", User.Role.OWNER)
        answer = logged_in(owner).patch(f"/api/users/{self.staff.pk}/", {"name": "Staff1", "email": "fixed@example.com",
                                                                         "phone": "0000000001", "role": "Receptionist"}, format="json")
        self.assertEqual(answer.status_code, 200, answer.data)
        self.assertEqual(self.email(), "fixed@example.com")

    def test_the_profile_screen_asks_for_the_password_and_never_saves_it_as_a_draft(self):
        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        self.assertIn("""pwBox('id="p-curpw" autocomplete="current-password"')""", js)  # a password box (type="password" inside pwBox)
        self.assertIn('current_password:val("p-curpw")', js)
        self.assertIn("Enter your current password to change your email.", js)
        # password boxes are left out of the saved drafts, also while the eye button shows them as plain text
        self.assertIn('el.type!=="password"&&!el.closest(".pw")', js)
