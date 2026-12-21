from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone

from accounts.validators import phone_validator
from core.activity import log_activity
from core.models import ActivityLog, System
from core.utils import end_of_month

MONEY = dict(max_digits=12, decimal_places=2)  # money is always Decimal, never float
MAX_TYPE_TEXT = 30  # the most characters of the words typed for the type "Other"


class Dealer(models.Model):
    """A supplier we buy medicines from."""

    name = models.CharField(max_length=100)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=10, blank=True, validators=[phone_validator])  # optional

    class Meta:
        ordering = ["name"]
        constraints = [
            # "Sharma Agency" and "sharma agency" are the same dealer.
            models.UniqueConstraint(Lower("name"), name="dealer_name_unique_ci"),
        ]

    def __str__(self):
        return self.name


class Medicine(models.Model):
    """An entry in the medicine master list. Stock is kept per batch (see Batch)."""

    class Type(models.TextChoices):
        TABLET = "Tablet", "Tablet"
        CAPSULE = "Capsule", "Capsule"
        SYRUP = "Syrup", "Syrup"
        INJECTION = "Injection", "Injection"
        SACHET = "Sachet", "Sachet"
        GEL = "Gel", "Gel"
        DROPS = "Drops", "Drops"
        OTHER = "Other", "Other"

    System = System  # Medicine.System.HOMEOPATHIC ...

    name = models.CharField(max_length=150)
    company = models.CharField(max_length=100)
    # Homeopathic, Ayurvedic or Allopathic. It decides which store name a bill is printed under. The screens and the
    # API always ask for it; the default only covers medicines made in code (tests, old data), which were all Homeopathic.
    system = models.CharField(max_length=20, choices=System.choices, default=System.HOMEOPATHIC)
    default_dealer = models.ForeignKey(Dealer, null=True, blank=True, on_delete=models.SET_NULL, related_name="medicines")
    type = models.CharField(max_length=20, choices=Type.choices, default=Type.OTHER)
    # When the type is "Other" the user says which: "Ointment", "Powder" ... It is what the screens show as the type.
    type_other = models.CharField(max_length=MAX_TYPE_TEXT, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    low_stock_limit = models.PositiveIntegerField(default=10)
    # "Deleting" a medicine only switches this off, so old bills keep working.
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            # Name + company must be unique among ACTIVE medicines, ignoring upper/lower case.
            # So "Arnica 30" by DemoCo and "Arnica 30" by Sample Labs can both exist.
            # A deleted medicine frees its name + company for reuse.
            models.UniqueConstraint(
                Lower("name"), Lower("company"), condition=models.Q(is_active=True),
                name="medicine_name_company_unique_active_ci",
            ),
        ]
        indexes = [models.Index(fields=["company"]), models.Index(fields=["is_active", "name"])]

    def __str__(self):
        return f"{self.name} ({self.company})"


class BatchQuerySet(models.QuerySet):
    def usable(self, on=None):
        """Batches that may be sold: not removed, not expired, and with stock left."""
        today = on or timezone.localdate()
        return self.filter(removed=False, qty_left__gt=0, expiry__gte=today)


class Batch(models.Model):
    """Stock of one medicine that came in on one dealer bill, with its own expiry."""

    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="batches")
    batch_no = models.CharField(max_length=50)
    mfg = models.DateField(null=True, blank=True)  # manufacturing month (optional), stored as month end
    expiry = models.DateField()  # always the last day of the expiry month
    qty_left = models.PositiveIntegerField(default=0)
    buy_price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    dealer = models.ForeignKey(Dealer, null=True, blank=True, on_delete=models.SET_NULL, related_name="batches")
    # SET_NULL: deleting old purchase history must never touch current stock.
    purchase = models.ForeignKey("Purchase", null=True, blank=True, on_delete=models.SET_NULL, related_name="batches")
    # True when expired stock was taken off the shelf (it no longer counts anywhere).
    removed = models.BooleanField(default=False)

    objects = BatchQuerySet.as_manager()

    class Meta:
        ordering = ["expiry", "id"]  # first-expiry-first-out order
        constraints = [
            # The same batch number cannot be added twice for the same medicine.
            models.UniqueConstraint(Lower("batch_no"), "medicine", name="batch_unique_per_medicine_ci"),
        ]
        indexes = [models.Index(fields=["medicine", "expiry"]), models.Index(fields=["expiry"])]

    def save(self, *args, **kwargs):
        # Expiry and mfg are months, so always keep the last day of the month.
        if self.expiry:
            self.expiry = end_of_month(self.expiry)
        if self.mfg:
            self.mfg = end_of_month(self.mfg)
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return self.expiry < timezone.localdate()

    def __str__(self):
        return f"{self.medicine.name} / {self.batch_no}"


class Purchase(models.Model):
    """A dealer's bill: either an order still on the way (pending) or stock that arrived (received)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RECEIVED = "received", "Received"

    dealer = models.ForeignKey(Dealer, on_delete=models.PROTECT, related_name="purchases")
    bill_no = models.CharField(max_length=50)  # the dealer's own bill number
    bill_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RECEIVED)
    expected_date = models.DateField(null=True, blank=True)  # for pending orders
    amount_paid = models.DecimalField(default=Decimal("0"), **MONEY)  # total of all payments
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-bill_date", "-id"]
        constraints = [
            # A dealer bill number can be entered only once per dealer.
            models.UniqueConstraint(Lower("bill_no"), "dealer", name="purchase_billno_unique_per_dealer_ci"),
        ]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["bill_date"])]

    def clean(self):
        if self.bill_date and self.bill_date > timezone.localdate():
            raise ValidationError({"bill_date": "Bill date cannot be in the future."})

    @property
    def total(self):
        """Bill total = sum of qty x buy price of all items (works with prefetched items)."""
        return sum((i.qty * i.buy_price for i in self.items.all()), Decimal("0"))

    @property
    def due(self):
        return self.total - self.amount_paid

    def record_payment(self, amount, date, mode, reference="", user=None):
        """Record a payment to the dealer for this bill.

        Rule: the amount must be more than 0 and never more than the amount still due.
        Runs in one transaction with the purchase row locked, so two payments made at the
        same moment cannot together go over the due amount.
        """
        amount = Decimal(amount)
        with transaction.atomic():
            purchase = Purchase.objects.select_for_update().get(pk=self.pk)
            if purchase.status != self.Status.RECEIVED:
                raise ValidationError("Payment can be recorded only after the order is received.")
            if amount <= 0:
                raise ValidationError("Enter an amount more than 0.")
            if amount > purchase.due:
                raise ValidationError(f"Amount cannot be more than the amount due (₹{purchase.due}).")
            payment = Payment.objects.create(
                purchase=purchase, amount=amount, date=date, mode=mode, reference=reference, created_by=user
            )
            purchase.amount_paid += amount
            purchase.save(update_fields=["amount_paid"])
            log_activity(
                user, ActivityLog.Action.PAYMENT_RECORDED,
                f"₹{amount} to {purchase.dealer.name} for bill {purchase.bill_no}",
            )
        self.amount_paid = purchase.amount_paid  # keep the caller's object up to date
        return payment

    def __str__(self):
        return f"{self.dealer.name} / {self.bill_no}"


class PurchaseItem(models.Model):
    """One medicine line on a dealer bill. Batch no. and expiry are filled in when it is received."""

    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="items")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="purchase_items")
    qty = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    buy_price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    batch_no = models.CharField(max_length=50, blank=True)
    mfg = models.DateField(null=True, blank=True)
    expiry = models.DateField(null=True, blank=True)

    @property
    def amount(self):
        return self.qty * self.buy_price

    def __str__(self):
        return f"{self.medicine.name} x {self.qty}"


class Payment(models.Model):
    """Money paid to a dealer against one dealer bill. Create it with Purchase.record_payment()."""

    class Mode(models.TextChoices):
        CASH = "Cash", "Cash"
        UPI = "UPI", "UPI"
        CHEQUE = "Cheque", "Cheque"
        BANK = "Bank", "Bank"

    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    date = models.DateField()
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.CASH)
    reference = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"₹{self.amount} on {self.date}"
