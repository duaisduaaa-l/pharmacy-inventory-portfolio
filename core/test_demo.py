"""Tests for demo mode: the safety switch, seed_demo, and the actions that are blocked in the demo."""
import os
from datetime import timedelta
from io import StringIO

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing.models import Bill, BillNumberCounter
from config.demo_guard import CONFIRM_PHRASE, validate_demo_settings
from inventory.models import Batch, Dealer, Medicine, Purchase
from inventory.services import units_in_stock

from .demo import DEMO_ACCOUNTS
from .models import ActivityLog, StoreSettings


def seed(*args):
    out = StringIO()
    call_command("seed_demo", *args, stdout=out)
    return out.getvalue()


class SafetySwitchTests(TestCase):
    def test_demo_mode_needs_the_second_confirmation(self):
        self.assertFalse(validate_demo_settings(False, ""))
        self.assertFalse(validate_demo_settings(False, CONFIRM_PHRASE))
        self.assertTrue(validate_demo_settings(True, CONFIRM_PHRASE))
        for wrong in ("", "True", "yes", CONFIRM_PHRASE + "x"):
            with self.assertRaises(ImproperlyConfigured, msg=wrong):
                validate_demo_settings(True, wrong)

    def test_demo_mode_is_off_by_default(self):
        from django.conf import settings

        self.assertFalse(settings.DEMO_MODE)

    def test_seed_demo_refuses_when_demo_mode_is_off_and_changes_nothing(self):
        with self.assertRaises(CommandError) as caught:
            seed()
        self.assertIn("only runs on the public demo site", str(caught.exception))
        with self.assertRaises(CommandError):
            seed("--reset")
        self.assertEqual((User.objects.count(), Medicine.objects.count()), (0, 0))

    def test_demo_box_is_not_shown_when_demo_mode_is_off(self):
        self.assertNotIn("demo", APIClient().get("/api/public/").data)


@override_settings(DEMO_MODE=True)
class SeedDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()

    def test_what_was_created(self):
        self.assertEqual(StoreSettings.load().store_name, "Demo Homeopathic Store")
        self.assertEqual(Medicine.objects.count(), 31)  # 20 Homeopathic, 4 Ayurvedic, 4 Allopathic, 3 Electrohomeopathic
        self.assertEqual({s: Medicine.objects.filter(system=s).count() for s in ("Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic")},
                         {"Homeopathic": 20, "Ayurvedic": 4, "Allopathic": 4, "Electrohomeopathic": 3})
        store = StoreSettings.load()
        self.assertEqual([i.name for i in store.infos()], ["Demo Homeopathic Store", "Demo Ayurvedic Store", "Demo Pharmacy", "Demo Electro Store"])
        self.assertTrue(all(i.licence.startswith("DEMO-LIC-") for i in store.infos()))  # made-up licence numbers
        for info in store.infos():  # every store has bills, each saved with its own name and licence number
            bills = Bill.objects.filter(system=info.system)
            self.assertEqual(set(bills.values_list("store_name", "store_licence")), {(info.name, info.licence)})
        self.assertEqual(Dealer.objects.count(), 3)
        self.assertGreater(Bill.objects.count(), 250)
        self.assertGreater(ActivityLog.objects.count(), 300)
        self.assertEqual(sorted(User.objects.values_list("username", flat=True)), ["demo.former", "demo.owner", "demo.staff"])
        self.assertFalse(User.objects.get(username="demo.former").is_active)

    def test_only_fake_names_everywhere(self):
        text = " ".join(list(Dealer.objects.values_list("name", flat=True)) + list(User.objects.values_list("name", flat=True))
                        + [StoreSettings.load().store_name, StoreSettings.load().address])
        # The real names are never written in this public file. Set them on your own computer before a release, e.g.
        # REAL_NAMES_TO_BLOCK="Name One,Name Two" (comma separated). With nothing set, this loop checks nothing.
        for real in filter(None, os.environ.get("REAL_NAMES_TO_BLOCK", "").split(",")):
            self.assertNotIn(real.strip(), text)
        self.assertTrue(all(u.email.endswith("@example.com") for u in User.objects.all()))

    def test_both_demo_accounts_can_log_in_with_the_published_passwords(self):
        for account in DEMO_ACCOUNTS.values():
            response = APIClient().post("/api/auth/login/", {"username": account["username"], "password": account["password"]}, format="json")
            self.assertEqual(response.status_code, 200, account)
            self.assertFalse(response.data["user"]["mustChange"])
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "demo.former", "password": "Demo@12345"}, format="json").status_code, 403)

    def test_demo_login_page_info(self):
        info = APIClient().get("/api/public/").data
        self.assertEqual(info["demo"]["owner"]["username"], "demo.owner")
        self.assertEqual(info["demo"]["receptionist"], {"username": "demo.staff", "password": "Demo@12345"})

    def test_bills_over_several_months_with_numbers_from_1001(self):
        for system in ("Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"):  # every store has its own series from 1001
            numbers = list(Bill.objects.filter(system=system).order_by("number").values_list("number", flat=True))
            self.assertTrue(numbers, system)
            self.assertEqual(numbers, list(range(1001, 1001 + len(numbers))), system)
            self.assertEqual(BillNumberCounter.objects.get(system=system).last_number, numbers[-1], system)
        oldest = Bill.objects.order_by("created_at").first()
        self.assertGreaterEqual((timezone.now() - oldest.created_at).days, 110)
        self.assertEqual(Bill.objects.filter(created_at__date=self.today).count(), 4)
        self.assertEqual(Bill.objects.filter(status="cancelled").count(), 1)
        self.assertEqual(Bill.objects.filter(status="cancel_requested").count(), 1)

    def test_bills_come_in_order_of_time(self):
        for system in ("Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"):  # inside a store, a higher number is a later bill
            pairs = list(Bill.objects.filter(system=system).order_by("number").values_list("created_at", flat=True))
            self.assertEqual(pairs, sorted(pairs), system)

    def test_alerts_have_something_to_show(self):
        today = self.today
        self.assertTrue(Batch.objects.filter(expiry__lt=today, removed=False, qty_left__gt=0).exists(), "expired stock")
        self.assertTrue(Batch.objects.filter(expiry__gte=today, expiry__lte=today + timedelta(days=30), qty_left__gt=0).exists(), "near expiry")
        self.assertTrue(Batch.objects.filter(removed=True).exists(), "expired batch taken off the shelf")
        usable = {m: sum(b.qty_left for b in Batch.objects.usable().filter(medicine=m)) for m in Medicine.objects.all()}
        self.assertTrue(any(0 < qty < m.low_stock_limit for m, qty in usable.items()), "low stock")
        self.assertTrue(any(qty == 0 for qty in usable.values()), "stock out")
        self.assertTrue(any(qty >= m.low_stock_limit for m, qty in usable.items()), "healthy stock too")
        self.assertFalse(Batch.objects.filter(qty_left__lt=0).exists())

    def test_dealer_bills_orders_and_payments(self):
        pending = Purchase.objects.filter(status="pending")
        self.assertEqual(pending.count(), 3)
        expected = sorted(p.expected_date for p in pending)
        self.assertLess(expected[0], self.today)       # a late order
        self.assertEqual(expected[1], self.today)      # one due today
        self.assertGreater(expected[2], self.today)    # one on the way
        received = Purchase.objects.filter(status="received")
        paid = [p.amount_paid for p in received]
        self.assertTrue(any(p.due == 0 for p in received), "a fully paid bill")
        self.assertTrue(any(0 < p.amount_paid < p.total for p in received), "a part paid bill")
        self.assertTrue(any(a == 0 for a in paid), "an unpaid bill")

    def test_activity_log_looks_lived_in(self):
        days = {a.time.date() for a in ActivityLog.objects.all()}
        self.assertGreater(len(days), 60)
        actions = set(ActivityLog.objects.values_list("action", flat=True))
        for action in ("Bill created", "Logged in", "Logged out", "Stock added", "Order placed", "Payment recorded",
                       "Cancel request", "Bill cancelled", "Price changed"):
            self.assertIn(action, actions)
        self.assertTrue(ActivityLog.objects.filter(warn=True).exists())

    def test_seeding_twice_without_reset_is_refused(self):
        before = Bill.objects.count()
        with self.assertRaises(CommandError) as caught:
            seed()
        self.assertIn("--reset", str(caught.exception))
        self.assertEqual(Bill.objects.count(), before)

    def test_reset_gives_the_same_fresh_data(self):
        before = (Bill.objects.count(), Medicine.objects.count(), Purchase.objects.count(), ActivityLog.objects.count(),
                  list(Bill.objects.order_by("system", "number").values_list("system", "number", "total")))
        client = APIClient()
        client.login(username="demo.owner", password="Demo@12345")
        seed("--reset")
        after = (Bill.objects.count(), Medicine.objects.count(), Purchase.objects.count(), ActivityLog.objects.count(),
                 list(Bill.objects.order_by("system", "number").values_list("system", "number", "total")))
        self.assertEqual(before, after)
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)  # old sessions are gone
        self.assertEqual(Bill.objects.order_by("number").first().number, 1001)

    def test_reset_removes_whatever_visitors_added_during_the_day(self):
        owner = User.objects.get(username="demo.owner")
        client = APIClient()
        client.force_login(owner)
        client.post("/api/dealers/", {"name": "Visitor Dealer"}, format="json")
        added = client.post("/api/users/", {"name": "Visitor", "username": "visitor", "email": "v@example.com", "phone": "9000000008",
                                            "role": "Owner", "temp_password": "Temp@2026x"}, format="json")
        # On the demo site a new user's username always gets the demo prefix, so the reset knows it may remove it.
        self.assertEqual(added.data["user"]["username"], "demo.visitor")
        self.assertTrue(Dealer.objects.filter(name="Visitor Dealer").exists())
        seed("--reset")  # a user added by a visitor must NOT stop the nightly reset
        self.assertFalse(Dealer.objects.filter(name="Visitor Dealer").exists())
        self.assertEqual(sorted(User.objects.values_list("username", flat=True)), ["demo.former", "demo.owner", "demo.staff"])

    def test_a_username_that_already_has_the_demo_prefix_is_kept_as_typed(self):
        client = APIClient()
        client.force_login(User.objects.get(username="demo.owner"))
        added = client.post("/api/users/", {"name": "Visitor", "username": "demo.two", "email": "v2@example.com", "phone": "9000000008",
                                            "role": "Receptionist", "temp_password": "Temp@2026x"}, format="json")
        self.assertEqual(added.data["user"]["username"], "demo.two")

    def test_reset_refuses_when_a_real_looking_user_exists(self):
        User.objects.create_user(username="real.owner",password="Strong#123", name="Real Person", email="r@example.org", phone="0000000001", role="owner")
        before = Bill.objects.count()
        with self.assertRaises(CommandError) as caught:
            seed("--reset")
        self.assertIn("Refusing to wipe", str(caught.exception))
        self.assertEqual((Bill.objects.count(), User.objects.filter(username="real.owner").count()), (before, 1))


@override_settings(DEMO_MODE=True)
class BlockedInDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()

    def setUp(self):
        cache.clear()
        self.owner = User.objects.get(username="demo.owner")
        self.staff = User.objects.get(username="demo.staff")
        self.o = APIClient()
        self.o.force_login(self.owner)

    def blocked(self, response):
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["detail"], "This is not available in the demo.")

    def test_delete_history_is_blocked_but_the_preview_still_works(self):
        body = {"what": "bills", "when": "3"}
        self.assertEqual(self.o.post("/api/history/preview/", body, format="json").status_code, 200)
        self.blocked(self.o.post("/api/history/delete/", {**body, "confirm": True}, format="json"))
        self.assertGreater(Bill.objects.count(), 250)

    def test_passwords_cannot_be_changed(self):
        self.blocked(self.o.post("/api/auth/change-password/", {"current_password": "Demo@12345", "new_password": "Other@12345"}, format="json"))
        self.blocked(self.o.post(f"/api/users/{self.staff.pk}/reset-password/", {"temp_password": "Temp@2026x"}, format="json"))
        self.blocked(APIClient().post("/api/auth/forgot/request/", {"username": "demo.owner"}, format="json"))
        self.blocked(APIClient().post("/api/auth/forgot/verify/", {"username": "demo.owner", "code": "123456", "new_password": "Other@12345"}, format="json"))
        self.assertTrue(User.objects.get(username="demo.staff").check_password("Demo@12345"))
        self.assertTrue(User.objects.get(username="demo.owner").check_password("Demo@12345"))

    def test_emails_cannot_be_changed_but_other_profile_fields_can(self):
        mine = {"name": "Demo Owner", "phone": "9000000001", "email": "demo.owner@example.com"}
        self.blocked(self.o.patch("/api/auth/me/", {**mine, "email": "me@example.org"}, format="json"))
        self.assertEqual(self.o.patch("/api/auth/me/", {**mine, "phone": "9000000099"}, format="json").status_code, 200)
        self.assertEqual(User.objects.get(username="demo.owner").email, "demo.owner@example.com")

    def test_the_sample_accounts_cannot_be_edited_or_locked_out(self):
        edit = {"name": "X", "email": "x@example.org", "phone": "9000000050", "role": "Receptionist"}
        self.blocked(self.o.patch(f"/api/users/{self.staff.pk}/", edit, format="json"))
        self.blocked(self.o.post(f"/api/users/{self.staff.pk}/set-active/", {"active": False}, format="json"))
        self.assertTrue(User.objects.get(username="demo.staff").is_active)

    def test_normal_demo_work_is_not_blocked(self):
        # a visitor can still make a bill, add users, change settings and use the app
        medicine = Batch.objects.usable().first().medicine
        bill = self.o.post("/api/bills/", {"patient": "Visitor", "items": [{"medId": str(medicine.pk), "qty": 1}]}, format="json")
        self.assertEqual(bill.status_code, 201, bill.data)
        created = self.o.post("/api/users/", {"name": "Visitor", "username": "visitor", "email": "v@example.com", "phone": "9000000008",
                                              "role": "Receptionist", "temp_password": "Temp@2026x"}, format="json")
        self.assertEqual(created.status_code, 201)
        edit = {"name": "Visitor 2", "email": "v2@example.com", "phone": "9000000008", "role": "Receptionist"}
        self.assertEqual(self.o.patch(f"/api/users/{created.data['user']['id']}/", edit, format="json").status_code, 200)
        self.assertEqual(self.o.patch("/api/store/", {"theme": "navy"}, format="json").status_code, 200)
        self.assertEqual(self.o.get("/api/reports/overview/").status_code, 200)

    def test_everything_works_normally_when_demo_mode_is_off(self):
        with override_settings(DEMO_MODE=False):
            self.assertEqual(self.o.post("/api/history/delete/", {"what": "bills", "when": "ever", "confirm": True}, format="json").status_code, 200)
