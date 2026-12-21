"""A Receptionist is never sent what the shop paid for its stock. The Owner is. One setting can change that."""
import json
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from core.permissions import can_see_buy_price
from inventory.models import Batch, Dealer, Medicine, Purchase

BATCH_BUY, RECEIVED_BUY, ORDER_BUY, PAID = "31.37", "41.41", "52.52", "17.17"
TOTALS = ["207.05", "157.56"]  # 5 x 41.41 and 3 x 52.52
SECRET_NUMBERS = [BATCH_BUY, RECEIVED_BUY, ORDER_BUY, PAID, *TOTALS]


def make_user(username, role):
    return User.objects.create_user(username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
                                    phone="9000000001", role=role)


@override_settings(RECEPTIONIST_SEES_BUY_PRICE=False)  # whatever the server's .env says: these tests describe the default
class BuyPriceTestCase(TestCase):
    def setUp(self):
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.today = timezone.localdate()
        self.expiry = (self.today + timedelta(days=800)).strftime("%Y-%m")
        self.dealer = Dealer.objects.create(name="Sample Agency")
        self.med = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("99.00"), default_dealer=self.dealer)
        Batch.objects.create(medicine=self.med, batch_no="A1", qty_left=100, buy_price=Decimal(BATCH_BUY), dealer=self.dealer,
                             expiry=self.today + timedelta(days=500))
        self.owner_api, self.staff_api = APIClient(), APIClient()
        self.owner_api.force_login(self.owner)
        self.staff_api.force_login(self.staff)
        item = {"medId": str(self.med.pk), "qty": 5, "buy": RECEIVED_BUY, "batch": "B9", "mfg": "", "exp": self.expiry}
        self.received = self.post(self.owner_api, "/api/purchases/", {"dealerId": str(self.dealer.pk), "billNo": "R-1",
                                  "date": self.today.isoformat(), "status": "received", "expected": None, "items": [item]}).json()["purchase"]["id"]
        self.post(self.owner_api, f"/api/purchases/{self.received}/payments/",
                  {"amount": PAID, "date": self.today.isoformat(), "mode": "Cash", "reference": ""})
        self.pending = self.post(self.owner_api, "/api/purchases/", {"dealerId": str(self.dealer.pk), "billNo": "P-1",
                                 "date": self.today.isoformat(), "status": "pending", "expected": (self.today + timedelta(days=5)).isoformat(),
                                 "items": [{"medId": str(self.med.pk), "qty": 3, "buy": ORDER_BUY}]}).json()["purchase"]["id"]

    def post(self, client, path, body):
        answer = client.post(path, body, format="json")
        self.assertLess(answer.status_code, 300, answer.content[:200])
        return answer

    @staticmethod
    def keys_in(data):
        found = set()
        if isinstance(data, dict):
            for key, value in data.items():
                found.add(key)
                found |= BuyPriceTestCase.keys_in(value)
        elif isinstance(data, list):
            for value in data:
                found |= BuyPriceTestCase.keys_in(value)
        return found

    def assert_hidden(self, answer, label):
        text = answer.content.decode("utf-8", "replace")
        for number in SECRET_NUMBERS + ["77.77", "61.61"]:
            self.assertNotIn(number, text, f"{label} shows {number}")
        try:
            self.assertFalse(self.keys_in(answer.json()) & {"buy", "buyPrice", "buy_price"}, f"{label} has a buy key")
        except ValueError:
            pass


class ReceptionistNeverReceivesBuyPriceTests(BuyPriceTestCase):
    def test_no_screen_data_a_receptionist_can_read_contains_a_buy_price(self):
        for url in ("/api/stock/", "/api/medicines/", f"/api/medicines/{self.med.pk}/batches/", "/api/dealers/", "/api/bills/",
                    "/api/auth/me/", "/api/store/", "/api/public/"):
            self.assert_hidden(self.staff_api.get(url), url)

    def test_pending_orders_and_batches_in_the_stock_data_have_no_money_at_all(self):
        data = self.staff_api.get("/api/stock/").json()
        self.assertEqual(len(data["purchases"]), 1)
        self.assertEqual(data["purchases"][0]["billNo"], "P-1")
        for line in data["purchases"][0]["items"]:
            self.assertNotIn("buy", line)
            self.assertEqual(line["qty"], 3)  # everything else about the order is still there
        for money in ("total", "paid", "payments"):
            self.assertNotIn(money, data["purchases"][0])
        for batch in data["batches"]:
            self.assertNotIn("buy", batch)
            self.assertIn("qty", batch)

    def test_the_receptionists_own_stock_in_works_and_the_answer_hides_the_price_she_typed(self):
        item = {"medId": str(self.med.pk), "qty": 2, "buy": "61.61", "batch": "B10", "mfg": "", "exp": self.expiry}
        answer = self.post(self.staff_api, "/api/purchases/", {"dealerId": str(self.dealer.pk), "billNo": "R-2", "date": self.today.isoformat(),
                                                               "status": "received", "expected": None, "items": [item]})
        self.assert_hidden(answer, "stock in")
        self.assertEqual(Batch.objects.get(batch_no="B10").buy_price, Decimal("61.61"))  # still saved, for the Owner

    def test_marking_an_order_received_hides_the_price(self):
        answer = self.post(self.staff_api, f"/api/purchases/{self.pending}/receive/", {"date": self.today.isoformat(),
                           "items": [{"batch": "RB1", "mfg": "", "exp": self.expiry}]})
        self.assert_hidden(answer, "receive")
        self.assertEqual(Batch.objects.get(batch_no="RB1").buy_price, Decimal(ORDER_BUY))

    def test_saving_a_bill_hides_the_price_of_the_batches_it_took_from(self):
        answer = self.post(self.staff_api, "/api/bills/", {"patient": "Test Patient", "age": 30, "address": "", "phone": "",
                                                           "items": [{"medId": str(self.med.pk), "qty": 1}]})
        self.assert_hidden(answer, "new bill")
        self.assertTrue(answer.json()["batches"])

    def test_an_import_with_a_buy_price_column_echoes_nothing_back(self):
        csv = (f"name,company,price,batch no,expiry,qty,buy price\nNew Med,DemoCo,10,IM1,{self.expiry},4,77.77\n").encode()
        for path in ("/api/import/preview/", "/api/import/commit/"):
            answer = self.staff_api.post(path, {"file": SimpleUploadedFile("m.csv", csv, content_type="text/csv")})
            self.assertEqual(answer.status_code, 200, path)
            self.assert_hidden(answer, path)
        self.assertEqual(Batch.objects.get(batch_no="IM1").buy_price, Decimal("77.77"))

    def test_owner_only_screens_stay_closed_to_her_so_the_totals_cannot_be_read_there(self):
        for url in ("/api/purchases/", "/api/dealers/dues/", "/api/reports/overview/", "/api/reports/sales/"):
            self.assertEqual(self.staff_api.get(url).status_code, 403, url)


class OwnerStillSeesEverythingTests(BuyPriceTestCase):
    def test_owner_gets_batch_and_order_prices_and_totals(self):
        stock = self.owner_api.get("/api/stock/").json()
        self.assertIn(float(BATCH_BUY), [b["buy"] for b in stock["batches"]])
        order = stock["purchases"][0]
        self.assertEqual(order["items"][0]["buy"], float(ORDER_BUY))
        self.assertEqual(order["total"], float(Decimal(ORDER_BUY) * 3))
        self.assertIn("paid", order)
        self.assertIn("payments", order)
        batches = self.owner_api.get(f"/api/medicines/{self.med.pk}/batches/").json()["batches"]
        self.assertTrue(all("buy" in b for b in batches))

    def test_owner_sees_the_dealer_bills_with_totals_and_payments(self):
        purchases = self.owner_api.get("/api/purchases/").json()["purchases"]
        received = next(p for p in purchases if p["billNo"] == "R-1")
        self.assertEqual(received["total"], float(Decimal(RECEIVED_BUY) * 5))
        self.assertEqual(received["paid"], float(PAID))
        self.assertEqual(received["items"][0]["buy"], float(RECEIVED_BUY))

    def test_owner_saving_stock_in_gets_the_price_back(self):
        item = {"medId": str(self.med.pk), "qty": 1, "buy": "61.61", "batch": "B11", "mfg": "", "exp": self.expiry}
        answer = self.post(self.owner_api, "/api/purchases/", {"dealerId": str(self.dealer.pk), "billNo": "R-3", "date": self.today.isoformat(),
                                                               "status": "received", "expected": None, "items": [item]})
        self.assertEqual(answer.json()["batches"][0]["buy"], 61.61)


class OneSettingDecidesTests(BuyPriceTestCase):
    def test_the_default_is_hidden_and_the_helper_follows_role_and_setting(self):
        text = Path(settings.BASE_DIR, "config/settings.py").read_text(encoding="utf-8")
        self.assertIn('RECEPTIONIST_SEES_BUY_PRICE = env.bool("RECEPTIONIST_SEES_BUY_PRICE", default=False)', text)
        self.assertTrue(can_see_buy_price(self.owner))
        self.assertFalse(can_see_buy_price(self.staff))
        with override_settings(RECEPTIONIST_SEES_BUY_PRICE=True):
            self.assertTrue(can_see_buy_price(self.staff))

    def test_when_the_owner_allows_it_the_receptionist_gets_the_prices_back_everywhere(self):
        with override_settings(RECEPTIONIST_SEES_BUY_PRICE=True):
            stock = self.staff_api.get("/api/stock/").json()
            self.assertIn(float(BATCH_BUY), [b["buy"] for b in stock["batches"]])
            self.assertEqual(stock["purchases"][0]["items"][0]["buy"], float(ORDER_BUY))
            self.assertTrue(self.staff_api.get("/api/auth/me/").json()["user"]["canSeeBuy"])

    def test_the_screens_are_told_by_the_server(self):
        self.assertFalse(self.staff_api.get("/api/auth/me/").json()["user"]["canSeeBuy"])
        self.assertTrue(self.owner_api.get("/api/auth/me/").json()["user"]["canSeeBuy"])

    def test_the_setting_is_documented_in_env_example(self):
        text = Path(settings.BASE_DIR, ".env.example").read_text(encoding="utf-8")
        self.assertIn("RECEPTIONIST_SEES_BUY_PRICE", text)


class ScreensFollowTheServerTests(TestCase):
    def test_every_buy_price_shown_on_a_screen_a_receptionist_can_open_is_behind_buyVisible(self):
        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        self.assertIn("const buyVisible=()=>!!me()?.canSeeBuy", js)
        # Every place that writes a saved buy price into the page sits inside a buyVisible() branch.
        for shown in re.finditer(r"\$\{\(?i[t]?\.(?:buy|qty\*i[t]?\.buy)", js):
            before = js[max(0, shown.start() - 220):shown.start()]
            self.assertIn("buyVisible()?", before, f"unguarded buy price in app.js near: {before[-80:]!r}")
        self.assertGreaterEqual(js.count("buyVisible()?"), 6)
