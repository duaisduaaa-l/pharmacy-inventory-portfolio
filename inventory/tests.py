from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from core.models import ActivityLog

from .models import Batch, Dealer, Medicine, Payment, Purchase, PurchaseItem


def make_dealer(name="Sharma Agency"):
    return Dealer.objects.create(name=name)


def make_medicine(name="Arnica 30", company="DemoCo", price="50.00", **extra):
    return Medicine.objects.create(name=name, company=company, price=Decimal(price), **extra)


def make_purchase(dealer=None, bill_no="INV-1", status=Purchase.Status.RECEIVED, items=((10, "20.00"),)):
    """A dealer bill with the given (qty, buy price) lines, all for one medicine."""
    purchase = Purchase.objects.create(
        dealer=dealer or Dealer.objects.get_or_create(name="Sharma Agency")[0],
        bill_no=bill_no, bill_date=timezone.localdate(), status=status,
    )
    medicine = Medicine.objects.get_or_create(name="Arnica 30", defaults=dict(company="DemoCo", price=Decimal("50")))[0]
    for qty, price in items:
        PurchaseItem.objects.create(purchase=purchase, medicine=medicine, qty=qty, buy_price=Decimal(price))
    return purchase


class UniquenessTests(TestCase):
    def test_dealer_name_is_unique_ignoring_case(self):
        make_dealer("Sharma Agency")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_dealer("sharma agency")

    def test_medicine_name_and_company_is_unique_among_active_only(self):
        first = make_medicine("Arnica 30", company="DemoCo")
        make_medicine("Arnica 30", company="Sample Labs")  # same name, other company: allowed
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_medicine("ARNICA 30", company="democo")  # same name + company, different case
        first.is_active = False  # "deleted" medicine frees its name + company
        first.save()
        make_medicine("Arnica 30", company="DemoCo")  # now allowed

    def test_batch_no_is_unique_per_medicine(self):
        a, b = make_medicine("Arnica 30"), make_medicine("Belladonna 30")
        expiry = timezone.localdate() + timedelta(days=200)
        Batch.objects.create(medicine=a, batch_no="B1", expiry=expiry, qty_left=5, buy_price=1)
        Batch.objects.create(medicine=b, batch_no="B1", expiry=expiry, qty_left=5, buy_price=1)  # other medicine: ok
        with self.assertRaises(IntegrityError), transaction.atomic():
            Batch.objects.create(medicine=a, batch_no="b1", expiry=expiry, qty_left=5, buy_price=1)

    def test_dealer_bill_no_is_unique_per_dealer(self):
        d1, d2 = make_dealer("A Agency"), make_dealer("B Agency")
        make_purchase(d1, "INV-1")
        make_purchase(d2, "INV-1")  # same number, other dealer: ok
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_purchase(d1, "inv-1")


class BatchTests(TestCase):
    def test_expiry_and_mfg_are_saved_as_month_end(self):
        batch = Batch.objects.create(
            medicine=make_medicine(), batch_no="B1", mfg=date(2026, 1, 5), expiry=date(2028, 2, 10),
            qty_left=1, buy_price=1,
        )
        self.assertEqual((batch.mfg, batch.expiry), (date(2026, 1, 31), date(2028, 2, 29)))

    def test_usable_skips_expired_removed_and_empty_batches(self):
        medicine, today = make_medicine(), timezone.localdate()

        def add(no, days, qty=5, removed=False):
            return Batch.objects.create(
                medicine=medicine, batch_no=no, expiry=today + timedelta(days=days), qty_left=qty,
                buy_price=1, removed=removed,
            )

        good = add("GOOD", 90)
        add("EXPIRED", -40)
        add("EMPTY", 90, qty=0)
        add("REMOVED", 90, removed=True)
        self.assertEqual(list(Batch.objects.usable()), [good])

    def test_batches_are_ordered_first_expiry_first(self):
        medicine, today = make_medicine(), timezone.localdate()
        late = Batch.objects.create(medicine=medicine, batch_no="L", expiry=today + timedelta(days=300), qty_left=1, buy_price=1)
        soon = Batch.objects.create(medicine=medicine, batch_no="S", expiry=today + timedelta(days=60), qty_left=1, buy_price=1)
        self.assertEqual(list(Batch.objects.all()), [soon, late])


class PurchaseTests(TestCase):
    def test_future_bill_date_is_rejected(self):
        purchase = Purchase(dealer=make_dealer(), bill_no="X", bill_date=timezone.localdate() + timedelta(days=1))
        with self.assertRaises(ValidationError):
            purchase.full_clean()

    def test_total_and_due(self):
        purchase = make_purchase(items=((10, "20.00"), (5, "10.50")))
        self.assertEqual(purchase.total, Decimal("252.50"))
        self.assertEqual(purchase.due, Decimal("252.50"))


class PaymentTests(TestCase):
    def setUp(self):
        self.purchase = make_purchase(items=((10, "20.00"),))  # total 200
        self.user = User.objects.create_user(
            username="owner", name="Owner", email="o@example.com", phone="0000000001",
            password="Strong#123", role=User.Role.OWNER,
        )
        self.today = timezone.localdate()

    def pay(self, amount):
        return self.purchase.record_payment(amount, self.today, Payment.Mode.UPI, "ref1", self.user)

    def test_payment_reduces_due_and_is_logged(self):
        self.pay("50.00")
        self.purchase.refresh_from_db()
        self.assertEqual((self.purchase.amount_paid, self.purchase.due), (Decimal("50.00"), Decimal("150.00")))
        self.assertEqual(self.purchase.payments.count(), 1)
        self.assertEqual(ActivityLog.objects.filter(action="Payment recorded").count(), 1)

    def test_exact_due_amount_is_allowed(self):
        self.pay("200.00")
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.due, 0)

    def test_payment_more_than_due_is_rejected(self):
        self.pay("150.00")
        with self.assertRaises(ValidationError):
            self.pay("50.01")  # only 50.00 is due
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.amount_paid, Decimal("150.00"))
        self.assertEqual(self.purchase.payments.count(), 1)

    def test_zero_or_negative_payment_is_rejected(self):
        for amount in ("0", "-5"):
            with self.assertRaises(ValidationError):
                self.pay(amount)

    def test_pending_order_cannot_be_paid(self):
        pending = make_purchase(bill_no="ORD-1", status=Purchase.Status.PENDING)
        with self.assertRaises(ValidationError):
            pending.record_payment("10", self.today, Payment.Mode.CASH)
