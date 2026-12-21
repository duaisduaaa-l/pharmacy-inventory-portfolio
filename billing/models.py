from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction

from accounts.validators import phone_validator
from core.models import System, bill_ref
from inventory.models import Batch, Medicine


class BillNumberCounter(models.Model):
    """One row for each store (system), holding the last bill number that store used.

    Every store has its own series, each starting at 1001: "Homeopathic #1004" and "Pharmacy #1004" are two different
    bills. Bill numbers come ONLY from here, so they never repeat, even if all old bills are deleted later.
    Call `next_number(system)` inside the same transaction that saves the bill:
    if the save fails, the number is rolled back too (no gaps from failed saves).
    """

    FIRST_NUMBER = 1001

    system = models.CharField(max_length=20, choices=System.choices, default=System.HOMEOPATHIC, unique=True)
    last_number = models.PositiveIntegerField(default=FIRST_NUMBER - 1)

    @classmethod
    def next_number(cls, system=System.HOMEOPATHIC):
        with transaction.atomic():
            # select_for_update locks the row, so two bills of the same store saved at the same moment
            # (on PostgreSQL) cannot get the same number.
            counter, _ = cls.objects.select_for_update().get_or_create(
                system=system, defaults={"last_number": cls.FIRST_NUMBER - 1}
            )
            counter.last_number += 1
            counter.save(update_fields=["last_number"])
            return counter.last_number

    @classmethod
    def next_numbers(cls):
        """The number each store will give to its next bill, for showing only (a store without a counter row yet starts at 1001)."""
        last = dict(cls.objects.values_list("system", "last_number"))
        return {system: last.get(system, cls.FIRST_NUMBER - 1) + 1 for system in System.values}

    def __str__(self):
        return f"{self.system}: last bill number {self.last_number}"


class Bill(models.Model):
    """A medicine bill given to a patient. Staff can never delete it, only cancel it."""

    class Status(models.TextChoices):
        PAID = "paid", "Paid"
        CANCEL_REQUESTED = "cancel_requested", "Cancel requested"
        CANCELLED = "cancelled", "Cancelled"

    # The number is only unique inside its store: Homeopathic #1004 and Pharmacy #1004 are different bills.
    number = models.PositiveIntegerField()
    # A bill has the medicines of ONE system (one store). A cart with more systems is saved as one bill per system.
    # What is printed at the top of the bill (the store's name, phone, address and licence number) is copied when the
    # bill is saved, so changing a store's details later never changes an old bill.
    system = models.CharField(max_length=20, choices=System.choices, default=System.HOMEOPATHIC, db_index=True)
    store_name = models.CharField(max_length=100, blank=True)
    store_phone = models.CharField(max_length=20, blank=True)
    store_address = models.CharField(max_length=255, blank=True)
    store_licence = models.CharField(max_length=100, blank=True)
    store_gstin = models.CharField(max_length=15, blank=True)
    store_footer = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    patient_name = models.CharField(max_length=100)  # required
    patient_age = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MaxValueValidator(120)])
    patient_address = models.CharField(max_length=255, blank=True)
    patient_phone = models.CharField(max_length=10, blank=True, validators=[phone_validator])  # optional
    total = models.DecimalField(max_digits=12, decimal_places=2)
    # Who made the bill. The name is copied so it stays correct whatever happens to the user.
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by_name = models.CharField(max_length=100)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PAID, db_index=True)
    cancel_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]  # newest first (the numbers of the stores are separate series)
        indexes = [models.Index(fields=["patient_name"])]
        constraints = [models.UniqueConstraint(fields=["system", "number"], name="bill_number_unique_per_store")]

    @property
    def ref(self):
        """"Homeopathic #1004": the store and its own number."""
        return bill_ref(self.system, self.number)

    def __str__(self):
        return f"{self.ref} for {self.patient_name}"


class BillItem(models.Model):
    """One medicine line on a bill. Name, company and price are copied at the time of sale,
    so later edits to the medicine never change an old bill."""

    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="items")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="bill_items")
    medicine_name = models.CharField(max_length=150)
    company = models.CharField(max_length=100)
    qty = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price = models.DecimalField(max_digits=10, decimal_places=2)  # price per unit at sale time

    class Meta:
        ordering = ["id"]  # lines stay in the order they were added

    @property
    def amount(self):
        return self.qty * self.price

    def __str__(self):
        return f"{self.medicine_name} x {self.qty}"


class BillItemBatch(models.Model):
    """Which batch (and how many units) a bill line took stock from.
    One line can use several batches. A cancelled bill puts the units back into the same batches."""

    bill_item = models.ForeignKey(BillItem, on_delete=models.CASCADE, related_name="allocations")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="bill_allocations")
    qty = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["id"]  # first-expiry batch first, as they were taken

    def __str__(self):
        return f"{self.batch} x {self.qty}"
