from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from inventory.models import Medicine

from .models import Bill, BillItem, BillNumberCounter


def make_bill(patient="Ravi"):
    """Create a minimal bill the same way the real save will: number from the counter."""
    return Bill.objects.create(
        number=BillNumberCounter.next_number(), patient_name=patient, total=Decimal("100"), created_by_name="Staff1"
    )


class BillNumberTests(TestCase):
    def test_numbers_start_at_1001_and_increase(self):
        self.assertEqual([BillNumberCounter.next_number() for _ in range(3)], [1001, 1002, 1003])

    def test_numbers_never_repeat_after_history_is_deleted(self):
        first, second = make_bill(), make_bill()
        self.assertEqual((first.number, second.number), (1001, 1002))
        Bill.objects.all().delete()  # what the Owner's "Delete history" does
        self.assertEqual(make_bill().number, 1003)

    def test_failed_save_gives_the_number_back(self):
        try:
            with transaction.atomic():
                BillNumberCounter.next_number()  # takes 1001 ...
                raise RuntimeError("bill save failed")  # ... but the whole save is rolled back
        except RuntimeError:
            pass
        self.assertEqual(BillNumberCounter.next_number(), 1001)

    def test_bill_number_must_be_unique(self):
        make_bill()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bill.objects.create(number=1001, patient_name="X", total=1, created_by_name="Y")


class BillRulesTests(TestCase):
    def test_patient_age_above_120_is_rejected(self):
        bill = Bill(number=1, patient_name="Ravi", patient_age=121, total=1, created_by_name="Y")
        with self.assertRaises(ValidationError):
            bill.full_clean()

    def test_patient_phone_must_be_10_digits_but_is_optional(self):
        bill = Bill(number=1, patient_name="Ravi", total=1, created_by_name="Y")
        bill.full_clean()  # no phone: fine
        bill.patient_phone = "12345"
        with self.assertRaises(ValidationError):
            bill.full_clean()

    def test_item_amount_uses_the_price_at_sale_time(self):
        medicine = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        item = BillItem.objects.create(
            bill=make_bill(), medicine=medicine, medicine_name="Arnica 30", company="DemoCo", qty=3, price=Decimal("50")
        )
        medicine.price = Decimal("60")  # later price change
        medicine.save()
        self.assertEqual(item.amount, Decimal("150"))
