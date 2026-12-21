"""Tests for the stock API: dealers, medicines, batches, Stock In, pending orders."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from core.models import ActivityLog

from .models import Batch, Dealer, Medicine, Purchase, PurchaseItem


def make_user(username, role):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role,
    )


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


def month_from_today(days):
    return (timezone.localdate() + timedelta(days=days)).strftime("%Y-%m")


def actions():
    return list(ActivityLog.objects.order_by("id").values_list("action", flat=True))


class StockTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.o = client_for(self.owner)
        self.s = client_for(self.staff)
        self.dealer = Dealer.objects.create(name="Sharma Agency")
        self.arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50.00"), low_stock_limit=10, default_dealer=self.dealer)
        self.belladonna = Medicine.objects.create(name="Belladonna 30", company="DemoCo", price=Decimal("45.00"))

    def line(self, medicine=None, qty=10, buy="20", batch="B1", exp=None, mfg=""):
        return {"medId": str((medicine or self.arnica).pk), "qty": qty, "buy": buy, "batch": batch,
                "exp": month_from_today(400) if exp is None else exp, "mfg": mfg}

    def bill(self, items=None, **change):
        data = {"dealerId": str(self.dealer.pk), "billNo": "INV-1", "date": timezone.localdate().isoformat(),
                "status": "received", "items": items if items is not None else [self.line()]}
        data.update(change)
        return data

    def pending_order(self, bill_no="ORD-1", items=None):
        items = items or [{"medId": str(self.arnica.pk), "qty": 5, "buy": "20"}, {"medId": str(self.belladonna.pk), "qty": 3, "buy": "18"}]
        response = self.o.post("/api/purchases/", self.bill(
            items=items, billNo=bill_no, status="pending", expected=(timezone.localdate() + timedelta(days=5)).isoformat()), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return Purchase.objects.get(pk=response.data["purchase"]["id"])


class RolePermissionTests(StockTestCase):
    def endpoints(self):
        m, d = self.arnica.pk, self.dealer.pk
        edit = {"name": "Arnica 30", "company": "DemoCo", "system": "Homeopathic", "type": "Drops", "price": "55", "low": 10}
        new_med = {"name": "Nux Vomica 30", "company": "DemoCo", "system": "Homeopathic", "type": "Drops", "price": "40", "low": 5}
        # (method, url, body, "owner" = Owner only, "all" = any logged-in user)
        return [
            ("get", "/api/stock/", None, "all"),
            ("get", "/api/dealers/", None, "all"),
            ("get", "/api/medicines/", None, "all"),
            ("get", f"/api/medicines/{m}/batches/", None, "all"),
            ("post", "/api/medicines/", new_med, "all"),
            ("post", "/api/purchases/", self.bill(), "all"),
            ("get", "/api/store/", None, "all"),
            ("post", "/api/dealers/", {"name": "New Dealer"}, "owner"),
            ("patch", f"/api/medicines/{m}/", edit, "owner"),
            ("delete", f"/api/medicines/{self.belladonna.pk}/", None, "owner"),
        ]

    def test_not_logged_in_gets_401(self):
        for method, url, body, _ in self.endpoints():
            self.assertEqual(getattr(APIClient(), method)(url, body, format="json").status_code, 401, f"{method} {url}")
        for url in ("/api/batches/1/remove/", "/api/purchases/1/receive/"):
            self.assertEqual(APIClient().post(url, {}, format="json").status_code, 401, url)

    def test_only_the_owner_can_remove_expired_stock(self):
        expired = Batch.objects.create(medicine=self.arnica, batch_no="OLD", expiry=timezone.localdate() - timedelta(days=40), qty_left=4, buy_price=1)
        self.assertEqual(self.s.post(f"/api/batches/{expired.pk}/remove/", format="json").status_code, 403)
        expired.refresh_from_db()
        self.assertFalse(expired.removed)
        self.assertEqual(self.o.post(f"/api/batches/{expired.pk}/remove/", format="json").status_code, 200)

    def test_receptionist_blocked_from_owner_endpoints(self):
        for method, url, body, who in self.endpoints():
            if who == "owner":
                self.assertEqual(getattr(self.s, method)(url, body, format="json").status_code, 403, f"{method} {url}")

    def test_receptionist_allowed_on_shared_endpoints(self):
        for method, url, body, who in self.endpoints():
            if who == "all":
                response = getattr(self.s, method)(url, body, format="json")
                self.assertIn(response.status_code, (200, 201), f"{method} {url} -> {response.status_code} {response.data}")

    def test_owner_allowed_everywhere(self):
        for method, url, body, _ in self.endpoints():
            response = getattr(self.o, method)(url, body, format="json")
            self.assertIn(response.status_code, (200, 201), f"{method} {url} -> {response.status_code} {response.data}")

    def test_user_who_must_set_a_password_is_blocked(self):
        self.staff.must_change_password = True
        self.staff.save()
        client = client_for(self.staff)
        for url in ("/api/stock/", "/api/dealers/", "/api/medicines/", "/api/store/"):
            self.assertEqual(client.get(url).status_code, 403, url)


class DealerTests(StockTestCase):
    def test_add_dealer(self):
        response = self.o.post("/api/dealers/", {"name": "  Gupta   Medicos ", "contact": "Anil", "phone": "00000 00004"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["dealer"]["name"], "Gupta Medicos")
        self.assertEqual(Dealer.objects.get(name="Gupta Medicos").phone, "0000000004")
        self.assertEqual(actions(), ["Dealer added"])

    def test_phone_is_optional_but_must_be_10_digits(self):
        self.assertEqual(self.o.post("/api/dealers/", {"name": "A"}, format="json").status_code, 201)
        bad = self.o.post("/api/dealers/", {"name": "B", "phone": "123"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("10-digit", bad.data["detail"])

    def test_duplicate_and_empty_name(self):
        dup = self.o.post("/api/dealers/", {"name": "sharma agency"}, format="json")
        self.assertEqual(dup.data["detail"], "This dealer is already in the list.")
        self.assertEqual(self.o.post("/api/dealers/", {"name": ""}, format="json").data["detail"], "Enter the dealer name.")


class MedicineTests(StockTestCase):
    def med(self, **change):
        data = {"name": "Nux Vomica 30", "company": "DemoCo", "system": "Homeopathic", "dealerId": str(self.dealer.pk), "type": "Drops",
                "price": "40.50", "low": 5}
        data.update(change)
        return data

    def test_receptionist_can_add_a_medicine(self):
        response = self.s.post("/api/medicines/", self.med(), format="json")
        self.assertEqual(response.status_code, 201)
        m = Medicine.objects.get(name="Nux Vomica 30")
        self.assertEqual((m.price, m.low_stock_limit, m.default_dealer, m.is_active), (Decimal("40.50"), 5, self.dealer, True))
        self.assertEqual(response.data["medicine"]["price"], 40.5)
        self.assertEqual(actions(), ["Medicine added"])

    def test_same_name_other_company_is_allowed_but_same_name_and_company_is_not(self):
        self.assertEqual(self.o.post("/api/medicines/", self.med(name="Arnica 30", company="Sample Labs"), format="json").status_code, 201)
        dup = self.o.post("/api/medicines/", self.med(name="ARNICA 30", company="democo"), format="json")
        self.assertEqual(dup.status_code, 400)
        self.assertEqual(dup.data["detail"], "This medicine is already in the list.")

    def test_validation(self):
        cases = [
            ({"name": ""}, "name and company"), ({"company": ""}, "name and company"), ({"price": ""}, "price per unit"),
            ({"price": "-1"}, "price above 0"), ({"price": "0"}, "price above 0"), ({"price": "999999999999"}, "too big"),
            ({"low": ""}, "low stock limit"), ({"low": -3}, "low stock limit"), ({"low": 10 ** 12}, "too big"),
            ({"type": "Potion"}, "medicine type"), ({"dealerId": "9999"}, "dealer"),
        ]
        for change, message in cases:
            response = self.o.post("/api/medicines/", self.med(**change), format="json")
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(message, response.data["detail"], change)

    def test_dealer_is_optional(self):
        self.assertEqual(self.o.post("/api/medicines/", self.med(dealerId=""), format="json").status_code, 201)

    def test_edit_logs_price_change_as_warning(self):
        response = self.o.patch(f"/api/medicines/{self.arnica.pk}/", self.med(name="Arnica 30", price="60"), format="json")
        self.assertEqual(response.status_code, 200)
        self.arnica.refresh_from_db()
        self.assertEqual(self.arnica.price, Decimal("60.00"))
        price = ActivityLog.objects.get(action="Price changed")
        self.assertEqual((price.detail, price.warn), ("Arnica 30: ₹50.00 → ₹60.00", True))
        self.assertIn("Medicine edited", actions())

    def test_edit_without_price_change_logs_no_price_line(self):
        self.o.patch(f"/api/medicines/{self.arnica.pk}/", self.med(name="Arnica 30 Plus", price="50.00"), format="json")
        self.assertEqual(actions(), ["Medicine edited"])

    def test_edit_cannot_clash_with_another_medicine_but_can_keep_its_own_name(self):
        clash = self.o.patch(f"/api/medicines/{self.arnica.pk}/", self.med(name="Belladonna 30"), format="json")
        self.assertEqual(clash.status_code, 400)
        same = self.o.patch(f"/api/medicines/{self.arnica.pk}/", self.med(name="Arnica 30", price="50"), format="json")
        self.assertEqual(same.status_code, 200)

    def test_delete_is_soft_and_frees_the_name(self):
        response = self.o.delete(f"/api/medicines/{self.belladonna.pk}/")
        self.assertEqual(response.status_code, 200)
        self.belladonna.refresh_from_db()
        self.assertFalse(self.belladonna.is_active)
        deleted = ActivityLog.objects.get(action="Medicine deleted")
        self.assertTrue(deleted.warn)
        self.assertEqual(self.o.get(f"/api/medicines/{self.belladonna.pk}/batches/").status_code, 200)  # history stays
        self.assertEqual(self.o.patch(f"/api/medicines/{self.belladonna.pk}/", self.med(), format="json").status_code, 404)
        self.assertEqual(self.o.post("/api/medicines/", self.med(name="Belladonna 30", company="DemoCo"), format="json").status_code, 201)

    def test_cannot_delete_while_stock_is_left(self):
        Batch.objects.create(medicine=self.arnica, batch_no="B1", expiry=timezone.localdate() + timedelta(days=100), qty_left=7, buy_price=1)
        response = self.o.delete(f"/api/medicines/{self.arnica.pk}/")
        self.assertEqual(response.status_code, 400)
        self.assertIn("7 units in stock", response.data["detail"])
        self.arnica.refresh_from_db()
        self.assertTrue(self.arnica.is_active)

    def test_cannot_delete_a_medicine_in_a_pending_order(self):
        self.pending_order()
        response = self.o.delete(f"/api/medicines/{self.arnica.pk}/")
        self.assertEqual(response.status_code, 400)
        self.assertIn("pending order", response.data["detail"])


class StockInReceivedTests(StockTestCase):
    def test_received_bill_adds_batches(self):
        items = [self.line(self.arnica, 10, "20.50", "B1", exp="2030-02", mfg="2025-01"),
                 self.line(self.belladonna, 4, "18", "B9", exp="2031-12")]
        response = self.s.post("/api/purchases/", self.bill(items=items), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        purchase = Purchase.objects.get()
        self.assertEqual((purchase.status, purchase.bill_no, purchase.dealer, purchase.created_by), ("received", "INV-1", self.dealer, self.staff))
        self.assertEqual(purchase.total, Decimal("10") * Decimal("20.50") + 4 * Decimal("18"))
        b1 = Batch.objects.get(batch_no="B1")
        self.assertEqual((b1.medicine, b1.qty_left, b1.buy_price, b1.dealer, b1.purchase), (self.arnica, 10, Decimal("20.50"), self.dealer, purchase))
        self.assertEqual((b1.expiry.isoformat(), b1.mfg.isoformat()), ("2030-02-28", "2025-01-31"))  # month ends
        self.assertEqual(len(response.data["batches"]), 2)
        self.assertEqual(actions(), ["Stock added"])
        self.assertEqual(ActivityLog.objects.get().detail, "INV-1 from Sharma Agency, 2 medicines added")

    def test_stock_endpoint_shows_new_stock(self):
        self.o.post("/api/purchases/", self.bill(), format="json")
        data = self.o.get("/api/stock/").data
        self.assertEqual([b["qty"] for b in data["batches"]], [10])
        self.assertEqual(data["batches"][0]["medId"], str(self.arnica.pk))
        self.assertEqual(data["purchases"], [])  # received bills are history: see GET /api/purchases/
        history = self.o.get("/api/purchases/").data["purchases"]
        self.assertEqual(history[0]["items"][0]["batch"], "B1")

    def test_validation_messages(self):
        today = timezone.localdate()
        cases = [
            ({"dealerId": ""}, "Select the dealer."), ({"dealerId": "9999"}, "Select the dealer."),
            ({"billNo": "  "}, "dealer's bill no."), ({"date": (today + timedelta(days=1)).isoformat()}, "cannot be in the future"),
            ({"items": []}, "Add at least one medicine."),
            ({"items": [self.line(exp="2020-01")]}, "already passed"),
            ({"items": [self.line(batch="")]}, "batch no. and expiry"), ({"items": [self.line(exp="")]}, "batch no. and expiry"),
            ({"items": [self.line(qty=0)]}, "quantity and buy price"), ({"items": [self.line(qty="2.5")]}, "whole number"),
            ({"items": [self.line(buy="-1")]}, "quantity and buy price"),
            ({"items": [self.line(mfg=month_from_today(60))]}, "cannot be in the future"),
            ({"items": [{**self.line(), "medId": "9999"}]}, "Pick a medicine"),
            ({"items": [self.line(), self.line(qty=2)]}, "entered twice"),
        ]
        for change, message in cases:
            response = self.o.post("/api/purchases/", self.bill(**change), format="json")
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(message, response.data["detail"], change)
        self.assertEqual((Purchase.objects.count(), Batch.objects.count()), (0, 0))

    def test_deleted_medicine_cannot_be_stocked(self):
        self.belladonna.is_active = False
        self.belladonna.save()
        response = self.o.post("/api/purchases/", self.bill(items=[self.line(self.belladonna)]), format="json")
        self.assertEqual(response.status_code, 400)

    def test_duplicate_bill_number_for_the_same_dealer(self):
        self.o.post("/api/purchases/", self.bill(), format="json")
        again = self.o.post("/api/purchases/", self.bill(items=[self.line(batch="B2")], billNo="inv-1"), format="json")
        self.assertEqual(again.status_code, 400)
        self.assertIn("already saved", again.data["detail"])
        other = Dealer.objects.create(name="Other Agency")
        ok = self.o.post("/api/purchases/", self.bill(items=[self.line(batch="B2")], dealerId=str(other.pk)), format="json")
        self.assertEqual(ok.status_code, 201)  # same bill no., different dealer: fine

    def test_batch_already_in_stock_is_refused_and_nothing_is_saved(self):
        Batch.objects.create(medicine=self.belladonna, batch_no="DUP", expiry=timezone.localdate() + timedelta(days=100), qty_left=1, buy_price=1)
        items = [self.line(self.arnica, batch="NEW1"), self.line(self.belladonna, batch="dup")]
        response = self.o.post("/api/purchases/", self.bill(items=items), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("already in stock", response.data["detail"])
        # all-or-nothing: the first line's batch and the purchase itself were rolled back
        self.assertEqual((Purchase.objects.count(), Batch.objects.filter(batch_no="NEW1").count()), (0, 0))
        self.assertEqual(ActivityLog.objects.count(), 0)


class PendingOrderTests(StockTestCase):
    def test_pending_order_makes_no_stock(self):
        purchase = self.pending_order()
        self.assertEqual((purchase.status, purchase.items.count(), Batch.objects.count()), ("pending", 2, 0))
        self.assertEqual(purchase.expected_date, timezone.localdate() + timedelta(days=5))
        self.assertEqual(actions(), ["Order placed"])
        self.assertIsNone(purchase.items.first().expiry)

    def test_pending_needs_an_expected_date(self):
        response = self.o.post("/api/purchases/", self.bill(items=[{"medId": str(self.arnica.pk), "qty": 1, "buy": "1"}], status="pending"), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("expected date", response.data["detail"])

    def rows(self, **change):
        row = {"batch": "R1", "exp": month_from_today(300)}
        row.update(change)
        return [row, {**row, "batch": "R2"}]

    def test_mark_received_adds_stock_for_every_line(self):
        purchase = self.pending_order()
        response = self.s.post(f"/api/purchases/{purchase.pk}/receive/", {"items": self.rows()}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        purchase.refresh_from_db()
        self.assertEqual((purchase.status, purchase.bill_date), ("received", timezone.localdate()))
        self.assertIsNotNone(purchase.received_at)
        batches = {b.batch_no: b for b in Batch.objects.all()}
        self.assertEqual((batches["R1"].medicine, batches["R1"].qty_left, batches["R1"].buy_price), (self.arnica, 5, Decimal("20.00")))
        self.assertEqual((batches["R2"].medicine, batches["R2"].qty_left), (self.belladonna, 3))
        self.assertEqual(batches["R1"].dealer, self.dealer)
        self.assertEqual(sorted(i.batch_no for i in purchase.items.all()), ["R1", "R2"])
        self.assertEqual(actions(), ["Order placed", "Order received"])

    def test_bill_date_can_be_set_when_receiving_but_not_in_the_future(self):
        purchase = self.pending_order()
        url = f"/api/purchases/{purchase.pk}/receive/"
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        future = self.o.post(url, {"items": self.rows(), "date": tomorrow}, format="json")
        self.assertEqual(future.status_code, 400)
        self.assertIn("cannot be in the future", future.data["detail"])
        bill_day = timezone.localdate() - timedelta(days=2)  # the date printed on the dealer's bill
        ok = self.o.post(url, {"items": self.rows(), "date": bill_day.isoformat()}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        purchase.refresh_from_db()
        self.assertEqual(purchase.bill_date, bill_day)
        self.assertEqual(ok.data["purchase"]["date"], bill_day.isoformat())

    def test_cannot_receive_twice(self):
        purchase = self.pending_order()
        self.o.post(f"/api/purchases/{purchase.pk}/receive/", {"items": self.rows()}, format="json")
        again = self.o.post(f"/api/purchases/{purchase.pk}/receive/", {"items": self.rows()}, format="json")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(Batch.objects.count(), 2)

    def test_receive_validation_and_nothing_saved_on_error(self):
        purchase = self.pending_order()
        url = f"/api/purchases/{purchase.pk}/receive/"
        cases = [
            ({"items": self.rows()[:1]}, "every medicine"), ({"items": self.rows(batch="")}, "batch no. and expiry"),
            ({"items": self.rows(exp="")}, "batch no. and expiry"), ({"items": self.rows(exp="2020-01")}, "already passed"),
            ({"items": [{"batch": "SAME", "exp": month_from_today(300)}, {"batch": "same", "exp": month_from_today(300)}]}, "entered twice"),
        ]
        # lines are for different medicines, so the same batch no. is allowed for them; use a pending order with one medicine twice
        same_med = self.pending_order("ORD-2", items=[{"medId": str(self.arnica.pk), "qty": 1, "buy": "1"}, {"medId": str(self.arnica.pk), "qty": 2, "buy": "1"}])
        for body, message in cases[:4]:
            response = self.o.post(url, body, format="json")
            self.assertEqual(response.status_code, 400, body)
            self.assertIn(message, response.data["detail"], body)
        twice = self.o.post(f"/api/purchases/{same_med.pk}/receive/", cases[4][0], format="json")
        self.assertIn("entered twice", twice.data["detail"])
        self.assertEqual(Batch.objects.count(), 0)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "pending")

    def test_receive_rolls_back_when_a_batch_is_already_in_stock(self):
        purchase = self.pending_order()
        Batch.objects.create(medicine=self.belladonna, batch_no="R2", expiry=timezone.localdate() + timedelta(days=100), qty_left=1, buy_price=1)
        response = self.o.post(f"/api/purchases/{purchase.pk}/receive/", {"items": self.rows()}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Batch.objects.filter(batch_no="R1").count(), 0)  # first line was rolled back
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "pending")

    def test_unknown_order(self):
        self.assertEqual(self.o.post("/api/purchases/9999/receive/", {"items": self.rows()}, format="json").status_code, 404)

    def test_stock_endpoint_gives_pending_orders_to_everyone_and_history_only_to_the_owner(self):
        self.pending_order()
        self.o.post("/api/purchases/", self.bill(), format="json")
        for client in (self.o, self.s):
            self.assertEqual([p["status"] for p in client.get("/api/stock/").data["purchases"]], ["pending"])
        self.assertEqual([p["status"] for p in self.o.get("/api/purchases/").data["purchases"]], ["received"])
        self.assertEqual(self.s.get("/api/purchases/").status_code, 403)


class BatchTests(StockTestCase):
    def batch(self, days, qty=6, no="B1"):
        return Batch.objects.create(medicine=self.arnica, batch_no=no, expiry=timezone.localdate() + timedelta(days=days), qty_left=qty, buy_price=2)

    def test_remove_expired_batch(self):
        expired = self.batch(-40)
        response = self.o.post(f"/api/batches/{expired.pk}/remove/", format="json")
        self.assertEqual(response.status_code, 200)
        expired.refresh_from_db()
        self.assertTrue(expired.removed)
        self.assertEqual(expired.qty_left, 6)  # the record stays; it just no longer counts
        self.assertEqual(response.data["batch"]["qty"], 0)
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.action, entry.warn), ("Expired stock removed", True))
        self.assertEqual(Batch.objects.usable().count(), 0)

    def test_only_expired_batches_can_be_removed(self):
        fresh = self.batch(100)
        response = self.o.post(f"/api/batches/{fresh.pk}/remove/", format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Only expired", response.data["detail"])
        fresh.refresh_from_db()
        self.assertFalse(fresh.removed)

    def test_cannot_remove_twice_or_an_empty_batch(self):
        expired = self.batch(-40)
        self.o.post(f"/api/batches/{expired.pk}/remove/", format="json")
        self.assertEqual(self.o.post(f"/api/batches/{expired.pk}/remove/", format="json").status_code, 400)
        empty = self.batch(-40, qty=0, no="B2")
        self.assertEqual(self.o.post(f"/api/batches/{empty.pk}/remove/", format="json").status_code, 400)
        self.assertEqual(self.o.post("/api/batches/9999/remove/", format="json").status_code, 404)

    def test_medicine_can_be_deleted_after_its_expired_stock_is_removed(self):
        expired = self.batch(-40)
        self.assertEqual(self.o.delete(f"/api/medicines/{self.arnica.pk}/").status_code, 400)
        self.o.post(f"/api/batches/{expired.pk}/remove/", format="json")
        self.assertEqual(self.o.delete(f"/api/medicines/{self.arnica.pk}/").status_code, 200)

    def test_medicine_batches_list_is_in_expiry_order(self):
        self.batch(300, no="LATE")
        self.batch(30, no="SOON")
        response = self.o.get(f"/api/medicines/{self.arnica.pk}/batches/")
        self.assertEqual([b["batch"] for b in response.data["batches"]], ["SOON", "LATE"])
        self.assertEqual(set(response.data["batches"][0]), {"id", "medId", "batch", "mfg", "exp", "qty", "buy", "dealerId", "removed"})


class StoreEndpointTests(StockTestCase):
    def test_store_details_and_settings(self):
        data = self.s.get("/api/store/").data
        self.assertEqual(data["settings"], {"expiryDays": 30, "billPaper": "A5"})
        self.assertEqual(set(data["clinic"]), {"name", "doctor", "phone", "address", "licence", "gstin", "footer"})
        self.assertEqual([s["system"] for s in data["stores"]], ["Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"])
        self.assertEqual(set(data["stores"][0]), {"system", "label", "name", "phone", "address", "licence", "gstin", "footer", "nextNumber"})
        self.assertEqual(data["theme"], "teal")
