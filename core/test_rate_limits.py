"""Guessing limits: per address, per username from new addresses, forgot-password codes, and the heavier screens."""
import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import otp
from accounts.models import PasswordResetOTP, User
from core.api import LIMITS

PASSWORD = "Strong#123"


def make_user(username, role=User.Role.OWNER):
    return User.objects.create_user(username=username, password=PASSWORD, name=username.title(), email=f"{username}@example.com",
                                    phone="9000000001", role=role)


def login(username, password, ip):
    return Client().post("/api/auth/login/", data=json.dumps({"username": username, "password": password}),
                         content_type="application/json", REMOTE_ADDR=ip)


def wrong(username, ip):
    return login(username, "Wrong#999", ip)


class LoginLimitTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner")

    def test_one_address_is_locked_after_30_wrong_passwords_even_for_different_usernames(self):
        codes = [wrong(f"person{i}", "10.0.0.1").status_code for i in range(31)]
        self.assertEqual(codes[:30], [400] * 30)
        self.assertEqual(codes[30], 429)
        # While that address is locked even the right password is refused from it ...
        self.assertEqual(login("owner", PASSWORD, "10.0.0.1").status_code, 429)
        # ... but everybody else is unaffected.
        self.assertEqual(login("owner", PASSWORD, "10.0.0.2").status_code, 200)

    def test_the_old_rule_for_one_username_from_one_address_is_unchanged(self):
        codes = [wrong("owner", "10.0.0.3").status_code for _ in range(6)]
        self.assertEqual(codes, [400, 400, 400, 400, 400, 429])
        self.assertEqual(wrong("someone-else", "10.0.0.3").status_code, 400)  # another username is not affected

    def test_guessing_one_username_from_many_addresses_is_stopped_for_new_addresses(self):
        codes = [wrong("owner", f"10.1.0.{i}").status_code for i in range(20)]
        self.assertEqual(codes, [400] * 20)
        self.assertEqual(wrong("owner", "10.1.1.1").status_code, 429)  # the 21st guess, from yet another address
        # even the right password is refused from an address that never logged in as this user (the price of this protection)
        self.assertEqual(login("owner", PASSWORD, "10.1.1.2").status_code, 429)
        # other usernames are not affected
        self.assertEqual(wrong("another", "10.1.1.1").status_code, 400)

    def test_the_owner_at_the_shop_keeps_getting_in_while_strangers_are_blocked(self):
        self.assertEqual(login("owner", PASSWORD, "10.2.0.1").status_code, 200)  # the shop's address becomes "known"
        for i in range(25):
            wrong("owner", f"10.2.1.{i}")
        self.assertEqual(login("owner", PASSWORD, "10.2.2.2").status_code, 429)  # a stranger's address: blocked
        self.assertEqual(login("owner", PASSWORD, "10.2.0.1").status_code, 200)  # the shop: still fine

    def test_a_known_address_is_still_limited_to_5_wrong_passwords(self):
        login("owner", PASSWORD, "10.3.0.1")
        codes = [wrong("owner", "10.3.0.1").status_code for _ in range(6)]
        self.assertEqual(codes, [400, 400, 400, 400, 400, 429])

    def test_an_unknown_username_gets_exactly_the_same_answers_as_a_real_one(self):
        real = [wrong("owner", "10.4.0.1") for _ in range(6)]
        fake = [wrong("nobody-here", "10.4.0.2") for _ in range(6)]
        self.assertEqual([r.status_code for r in real], [r.status_code for r in fake])
        self.assertEqual([r.json() for r in real], [r.json() for r in fake])

    def test_a_successful_login_is_not_counted_as_a_failure(self):
        for _ in range(40):
            self.assertEqual(login("owner", PASSWORD, "10.5.0.1").status_code, 200)

    def test_five_typing_mistakes_by_one_person_never_lock_anybody_else(self):
        for _ in range(4):
            wrong("owner", "10.6.0.1")
        self.assertEqual(login("owner", PASSWORD, "10.6.0.2").status_code, 200)


class ForgotPasswordCodeLimitTests(TestCase):
    NEW_PASSWORD = "Fresh#Pass99"

    def setUp(self):
        cache.clear()
        self.owner = make_user("owner")

    def verify(self, code, ip, username="owner"):
        return Client().post("/api/auth/forgot/verify/", data=json.dumps({"username": username, "code": code, "new_password": self.NEW_PASSWORD}),
                             content_type="application/json", REMOTE_ADDR=ip)

    def give_code(self, code="123456"):
        PasswordResetOTP.objects.filter(user=self.owner).update(used=True)
        PasswordResetOTP.objects.create(user=self.owner, code_hash=otp._hash(self.owner, code),
                                        expires_at=timezone.now() + timedelta(minutes=10))

    def test_one_address_may_try_20_codes_in_15_minutes_then_it_is_stopped(self):
        codes = [self.verify("000000", "10.7.0.1", username=f"person{i}").status_code for i in range(21)]
        self.assertEqual(codes[:20], [400] * 20)
        self.assertEqual(codes[20], 429)
        self.assertEqual(self.verify("000000", "10.7.0.2", username="person99").status_code, 400)  # other addresses are fine

    def test_one_username_is_locked_after_10_wrong_codes_from_any_addresses(self):
        self.give_code()
        for i in range(10):
            self.assertEqual(self.verify("000000", f"10.8.0.{i}").status_code, 400)
        self.assertEqual(self.verify("123456", "10.8.1.1").status_code, 429)  # even the right code, from a new address
        self.assertFalse(User.objects.get(pk=self.owner.pk).check_password(self.NEW_PASSWORD))

    def test_a_right_code_before_the_limit_works_and_resets_the_count(self):
        self.give_code()
        for i in range(9):
            self.verify("000000", f"10.9.0.{i}")
        self.give_code()  # the first code died after 5 wrong tries (an older rule), so the person asks for a new one
        self.assertEqual(self.verify("123456", "10.9.1.1").status_code, 200)
        self.assertTrue(User.objects.get(pk=self.owner.pk).check_password(self.NEW_PASSWORD))
        self.give_code("654321")
        for i in range(9):  # 9 more wrong codes: the earlier 9 no longer count, so no lock yet
            self.assertEqual(self.verify("000000", f"10.9.2.{i}").status_code, 400)

    def test_unknown_usernames_are_counted_the_same_way_so_nothing_is_revealed(self):
        codes = [self.verify("000000", f"10.10.0.{i}", username="not-a-user").status_code for i in range(11)]
        self.assertEqual(codes, [400] * 10 + [429])

    def test_asking_for_a_code_keeps_its_old_limits(self):
        request = lambda ip: Client().post("/api/auth/forgot/request/", data=json.dumps({"username": "owner"}),  # noqa: E731
                                           content_type="application/json", REMOTE_ADDR=ip)
        self.assertEqual([request("10.11.0.1").status_code for _ in range(4)], [200, 200, 200, 429])


class HeavyScreenLimitTests(TestCase):
    """Every heavy screen answers 429 (with Retry-After) once one person calls it too often, and other people are not affected."""

    def setUp(self):
        cache.clear()
        self.owner = make_user("owner")
        self.other_owner = make_user("owner2")
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)

    def client_for(self, user):
        c = APIClient()
        c.force_login(user)
        return c

    def calls(self):
        csv = lambda: SimpleUploadedFile("m.csv", b"name,company,price\nArnica,DemoCo,10\n", content_type="text/csv")  # noqa: E731
        return [
            ("reports", self.owner, lambda c: c.get("/api/reports/overview/")),
            ("reports", self.owner, lambda c: c.get("/api/reports/sales/")),
            ("activity", self.owner, lambda c: c.get("/api/activity/")),
            ("activity", self.owner, lambda c: c.get("/api/activity/summary/")),
            ("bills-search", self.staff, lambda c: c.get("/api/bills/?q=a")),
            ("bills-search", self.owner, lambda c: c.get("/api/bills/summary/")),
            ("purchases-list", self.owner, lambda c: c.get("/api/purchases/")),
            ("import", self.staff, lambda c: c.post("/api/import/preview/", {"file": csv()})),
            ("import", self.staff, lambda c: c.post("/api/import/commit/", {"file": csv()})),
            ("history-preview", self.owner, lambda c: c.post("/api/history/preview/", {"what": "bills", "when": "all"}, format="json")),
        ]

    def test_each_heavy_screen_is_limited_per_person(self):
        for scope, user, call in self.calls():
            cache.clear()
            with mock.patch.dict(LIMITS, {scope: (2, 300)}):
                client = self.client_for(user)
                answers = [call(client).status_code for _ in range(3)]
                self.assertNotEqual(answers[0], 429, scope)
                self.assertEqual(answers[2], 429, scope)
                blocked = call(client)
                self.assertEqual(blocked.status_code, 429)
                self.assertIn("too fast", blocked.json()["detail"])
                self.assertEqual(blocked["Retry-After"], "300")
                # another person, and another screen of the same person, still work
                if user is self.owner:
                    self.assertNotEqual(call(self.client_for(self.other_owner)).status_code, 429, scope)

    def test_the_limits_are_far_above_what_a_person_does_by_hand(self):
        self.assertGreaterEqual(LIMITS["bills-search"][0] / LIMITS["bills-search"][1] * 60, 100)  # 100+ searches a minute
        for scope in ("reports", "activity", "purchases-list"):
            self.assertGreaterEqual(LIMITS[scope][0] / LIMITS[scope][1] * 60, 40, scope)
        self.assertGreaterEqual(LIMITS["import"][0], 20)

    def test_ordinary_use_never_comes_near_a_limit(self):
        client = self.client_for(self.owner)
        for _ in range(60):
            for url in ("/api/bills/?q=a", "/api/reports/overview/", "/api/activity/", "/api/purchases/"):
                self.assertEqual(client.get(url).status_code, 200, url)
