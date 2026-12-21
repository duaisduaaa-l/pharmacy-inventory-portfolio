"""Tests for Dealers & Purchases: payments, dues, purchase history search and filters."""
import threading
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from core.models import ActivityLog

from .models import Dealer, Medicine, Payment, Purchase, PurchaseItem


def make_user(username, role):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role)


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


def make_purchase(dealer, bill_no, lines=((10, "20"),), paid="0", days_ago=0, medicine=None, status="received"):
    purchase = Purchase.objects.create(
        dealer=dealer, bill_no=bill_no, bill_date=timezone.localdate() - timedelta(days=days_ago), status=status,
        expected_date=timezone.localdate() if status == "pending" else None, amount_paid=Decimal(paid))
    medicine = medicine or Medicine.objects.get_or_create(name="Arnica 30", company="DemoCo", defaults={"price": 50})[0]
    for qty, price in lines:
        PurchaseItem.objects.create(purchase=purchase, medicine=medicine, qty=qty, buy_price=Decimal(price))
    return purchase


class PurchaseTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = client_for(self.owner), client_for(self.staff)
        self.sharma = Dealer.objects.create(name="Sharma Agency", phone="0000000005")
        self.gupta = Dealer.objects.create(name="Gupta Medicos")

    def pay(self, purchase, amount, client=None, **change):
        change = {("amount" if k == "amount_" else k): v for k, v in change.items()}
        data = {"amount": str(amount), "date": timezone.localdate().isoformat(), "mode": "UPI", "reference": "ref1"}
        data.update(change)
        return (client or self.o).post(f"/api/purchases/{purchase.pk}/payments/", data, format="json")


class PaymentTests(PurchaseTestCase):
    def setUp(self):
        super().setUp()
        self.bill = make_purchase(self.sharma, "INV-1", lines=((10, "20"), (5, "10")))  # total 250

    def test_payment_reduces_the_amount_due(self):
        response = self.pay(self.bill, "100")
        self.assertEqual(response.status_code, 201, response.data)
        data = response.data["purchase"]
        self.assertEqual((data["total"], data["paid"]), (250.0, 100.0))
        self.assertEqual(data["payments"], [{"amt": 100.0, "date": timezone.localdate().isoformat(), "mode": "UPI", "ref": "ref1"}])
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.action, entry.detail), ("Payment recorded", "₹100.00 to Sharma Agency for bill INV-1"))

    def test_payment_can_never_be_more_than_the_amount_due(self):
        self.pay(self.bill, "200")
        response = self.pay(self.bill, "50.01")
        self.assertEqual(response.status_code, 400)
        self.assertIn("more than the amount due", response.data["detail"])
        self.assertEqual(self.pay(self.bill, "50").status_code, 201)  # exactly what is left
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.due, 0)
        self.assertEqual(self.pay(self.bill, "1").status_code, 400)  # nothing is due any more
        self.assertEqual(self.bill.payments.count(), 2)

    def test_bad_input(self):
        cases = [({"amount_": ""}, "amount paid"), ({"amount_": "0"}, "amount paid"), ({"amount_": "-5"}, "amount paid"),
                 ({"amount_": "abc"}, "amount paid"), ({"mode": "Barter"}, "how it was paid"), ({"mode": ""}, "how it was paid"),
                 ({"date": (timezone.localdate() + timedelta(days=1)).isoformat()}, "cannot be in the future"), ({"date": ""}, "payment date")]
        for change, message in cases:
            response = self.pay(self.bill, "10", **change)
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(message, response.data["detail"], change)
        self.assertEqual(Payment.objects.count(), 0)

    def test_pending_order_cannot_be_paid(self):
        order = make_purchase(self.sharma, "ORD-1", status="pending")
        self.assertEqual(self.pay(order, "10").status_code, 400)

    def test_only_the_owner_can_record_payments(self):
        self.assertEqual(self.pay(self.bill, "10", client=self.s).status_code, 403)
        self.assertEqual(self.pay(self.bill, "10", client=APIClient()).status_code, 401)
        self.assertEqual(self.pay(Purchase(pk=999), "10").status_code, 404)
        self.assertEqual(Payment.objects.count(), 0)


class TwoPaymentsAtOnceTests(TransactionTestCase):
    def test_two_simultaneous_payments_cannot_together_pass_the_due_amount(self):
        cache.clear()
        owner = make_user("owner", User.Role.OWNER)
        bill = make_purchase(Dealer.objects.create(name="D"), "INV-1", lines=((10, "10"),))  # due 100
        barrier = threading.Barrier(2)
        results = []

        def pay():
            try:
                barrier.wait(timeout=10)
                Purchase.objects.get(pk=bill.pk).record_payment(Decimal("60"), timezone.localdate(), "Cash", "", owner)
                results.append("paid")
            except Exception as error:
                results.append(type(error).__name__)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=pay) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        bill.refresh_from_db()
        self.assertEqual(sorted(results), ["ValidationError", "paid"], results)
        self.assertEqual(bill.amount_paid, Decimal("60"))


class DuesTests(PurchaseTestCase):
    def test_dues_per_dealer_count_only_received_bills(self):
        make_purchase(self.sharma, "S1", lines=((10, "20"),), paid="50")          # 200, paid 50
        make_purchase(self.sharma, "S2", lines=((5, "10"),), paid="50")           # 50, paid 50
        make_purchase(self.gupta, "G1", lines=((1, "100"),))                      # 100, unpaid
        make_purchase(self.gupta, "G-ORDER", lines=((9, "99"),), status="pending")  # not delivered: ignored
        data = self.o.get("/api/dealers/dues/").data
        by_name = {d["name"]: d for d in data["dealers"]}
        self.assertEqual((by_name["Sharma Agency"]["total"], by_name["Sharma Agency"]["paid"], by_name["Sharma Agency"]["due"]), (250.0, 100.0, 150.0))
        self.assertEqual((by_name["Gupta Medicos"]["total"], by_name["Gupta Medicos"]["due"], by_name["Gupta Medicos"]["deliveries"]), (100.0, 100.0, 1))
        self.assertEqual((data["total"], data["paid"], data["due"]), (350.0, 100.0, 250.0))

    def test_dealer_without_purchases_shows_zero(self):
        data = self.o.get("/api/dealers/dues/").data
        self.assertEqual([(d["total"], d["due"]) for d in data["dealers"]], [(0.0, 0.0), (0.0, 0.0)])

    def test_owner_only(self):
        self.assertEqual(self.s.get("/api/dealers/dues/").status_code, 403)
        self.assertEqual(APIClient().get("/api/dealers/dues/").status_code, 401)


class PurchaseHistoryTests(PurchaseTestCase):
    def setUp(self):
        super().setUp()
        self.nux = Medicine.objects.create(name="Nux Vomica 30", company="DemoCo", price=40)
        self.p1 = make_purchase(self.sharma, "INV-100", lines=((10, "20"),), paid="200", days_ago=5)   # Paid
        self.p2 = make_purchase(self.sharma, "INV-200", lines=((10, "20"),), paid="50", days_ago=3)    # Part paid
        self.p3 = make_purchase(self.gupta, "GM-1", lines=((4, "25"),), days_ago=1, medicine=self.nux)  # Unpaid
        make_purchase(self.gupta, "ORD-9", status="pending")

    def ask(self, query=""):
        response = self.o.get("/api/purchases/" + query)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def numbers(self, query=""):
        return [p["billNo"] for p in self.ask(query)["purchases"]]

    def test_newest_first_and_pending_orders_are_not_history(self):
        self.assertEqual(self.numbers(), ["GM-1", "INV-200", "INV-100"])

    def test_filter_by_dealer(self):
        self.assertEqual(self.numbers(f"?dealer={self.sharma.pk}"), ["INV-200", "INV-100"])
        self.assertEqual(self.numbers(f"?dealer={self.gupta.pk}"), ["GM-1"])

    def test_filter_by_payment_state(self):
        self.assertEqual(self.numbers("?pay=Paid"), ["INV-100"])
        self.assertEqual(self.numbers("?pay=Part%20paid"), ["INV-200"])
        self.assertEqual(self.numbers("?pay=Unpaid"), ["GM-1"])

    def test_search_by_bill_number_dealer_or_medicine(self):
        self.assertEqual(self.numbers("?q=inv-2"), ["INV-200"])
        self.assertEqual(self.numbers("?q=gupta"), ["GM-1"])
        self.assertEqual(self.numbers("?q=nux"), ["GM-1"])
        self.assertEqual(self.numbers("?q=arnica"), ["INV-200", "INV-100"])
        self.assertEqual(self.numbers("?q=nothing-like-this"), [])

    def test_summary_cards_follow_the_dealer_filter_but_not_the_pay_filter(self):
        data = self.ask(f"?dealer={self.sharma.pk}&pay=Paid")
        self.assertEqual([p["billNo"] for p in data["purchases"]], ["INV-100"])
        summary = data["summary"]
        self.assertEqual((summary["deliveries"], summary["total"], summary["paid"], summary["due"]), (2, 400.0, 250.0, 150.0))
        self.assertEqual((summary["billsPaid"], summary["billsNotPaid"], summary["lastBillNo"]), (1, 1, "INV-200"))
        self.assertEqual(data["count"], 1)

    def test_rows_have_items_total_and_payments(self):
        row = self.ask(f"?dealer={self.gupta.pk}")["purchases"][0]
        self.assertEqual((row["total"], row["paid"], row["payments"]), (100.0, 0.0, []))
        self.assertEqual(row["items"][0]["qty"], 4)

    def test_paging(self):
        data = self.ask("?limit=2&offset=2")
        self.assertEqual(([p["billNo"] for p in data["purchases"]], data["count"]), (["INV-100"], 3))

    def test_owner_only_for_history(self):
        self.assertEqual(self.s.get("/api/purchases/").status_code, 403)
        self.assertEqual(APIClient().get("/api/purchases/").status_code, 401)
