"""Input checks and JSON shapes for dealers, medicines, batches and purchases.

JSON field names match the front-end demo (medId, dealerId, billNo, exp, qty, buy ...),
so the screens need very few changes. Ids are sent as strings.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from accounts.serializers import PhoneField
from core.utils import end_of_month

from .models import MAX_TYPE_TEXT, Dealer, Medicine, Payment, Purchase

# The biggest quantity one line may have. Far above anything a shop enters, and it keeps a typing mistake
# (or a bad file) from reaching the database's own number limit, which would be a server error.
MAX_UNITS = 1_000_000
# The most medicine lines one dealer bill may have. A real bill is far smaller; the limit keeps one request from
# creating thousands of rows and locking the database for a long time.
MAX_LINES_PER_PURCHASE = 300
# Dealer bills and payments are recent business. A date from the year 0001 is a typing mistake that would also upset
# the reports and the date pickers, so nothing older than this many years is accepted.
MAX_AGE_YEARS = 10
SYSTEM_MESSAGE = "Choose the system: Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic."
OTHER_TYPE_MESSAGE = "Specify the type (up to 30 characters)."

# ---------- JSON shapes (what the screens receive) ----------
def dealer_json(d):
    return {"id": str(d.pk), "name": d.name, "contact": d.contact_person, "phone": d.phone}


def medicine_json(m):
    return {
        "id": str(m.pk), "name": m.name, "company": m.company, "system": m.system,
        "dealerId": str(m.default_dealer_id) if m.default_dealer_id else "",
        "type": m.type, "typeOther": m.type_other, "price": float(m.price), "low": m.low_stock_limit, "active": m.is_active,
    }


def batch_json(b, show_buy=True):
    """`show_buy` False (a Receptionist) leaves the buy price out."""
    data = {
        "id": str(b.pk), "medId": str(b.medicine_id), "batch": b.batch_no,
        "mfg": b.mfg.isoformat() if b.mfg else "", "exp": b.expiry.isoformat(),
        # A batch taken off the shelf no longer counts as stock.
        "qty": 0 if b.removed else b.qty_left,
        "buy": float(b.buy_price), "dealerId": str(b.dealer_id) if b.dealer_id else "", "removed": b.removed,
    }
    if not show_buy:
        del data["buy"]
    return data


def purchase_json(p, show_buy=True):
    """`paid` and `payments` are filled in for the Owner's Dealers & Purchases screen (Phase 6).
    `show_buy` False (a Receptionist) leaves out every amount: the buy price of each line, the total, what was paid."""
    data = {
        "id": str(p.pk), "dealerId": str(p.dealer_id), "billNo": p.bill_no, "date": p.bill_date.isoformat(),
        "status": p.status, "expected": p.expected_date.isoformat() if p.expected_date else "",
        "paid": float(p.amount_paid), "total": float(p.total),
        "items": [
            {"medId": str(i.medicine_id), "qty": i.qty, "buy": float(i.buy_price), "batch": i.batch_no,
             "mfg": i.mfg.isoformat() if i.mfg else "", "exp": i.expiry.isoformat() if i.expiry else ""}
            for i in p.items.all()
        ],
        "payments": [
            {"amt": float(x.amount), "date": x.date.isoformat(), "mode": x.mode, "ref": x.reference}
            for x in p.payments.all()
        ],
    }
    if not show_buy:
        for line in data["items"]:
            del line["buy"]
        for money in ("total", "paid", "payments"):
            del data[money]
    return data


# ---------- Input ----------
class DealerSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, error_messages={"required": "Enter the dealer name.", "blank": "Enter the dealer name."})
    contact = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")

    def validate_name(self, value):
        value = " ".join(value.split())
        if Dealer.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("This dealer is already in the list.")
        return value

    def validate_phone(self, value):
        if not value.strip():
            return ""
        return PhoneField(error_messages={"bad_phone": "Enter a 10-digit phone number, or leave phone empty."}).run_validation(value)


class MedicineSerializer(serializers.Serializer):
    """Add or edit a medicine. `self.instance` is set when editing."""

    name = serializers.CharField(max_length=150, error_messages={"required": "Enter the medicine name and company.", "blank": "Enter the medicine name and company."})
    company = serializers.CharField(max_length=100, error_messages={"required": "Enter the medicine name and company.", "blank": "Enter the medicine name and company."})
    dealerId = serializers.CharField(required=False, allow_blank=True, default="")
    # Required: the system decides which store name the bill is printed under. (A missing value is never guessed.)
    system = serializers.ChoiceField(choices=Medicine.System.values, error_messages={
        "invalid_choice": SYSTEM_MESSAGE, "required": SYSTEM_MESSAGE, "blank": SYSTEM_MESSAGE, "null": SYSTEM_MESSAGE})
    type = serializers.ChoiceField(choices=Medicine.Type.values, error_messages={"invalid_choice": "Choose a medicine type.", "required": "Choose a medicine type."})
    # The words for the type "Other" (required then, up to 30 characters). For any other type they are not kept.
    typeOther = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="", error_messages={"invalid": OTHER_TYPE_MESSAGE})
    # A price of 0 would make free bills, so the smallest price is 1 paisa (same rule as the Medicine model).
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"), error_messages={
        "required": "Enter the price per unit.", "invalid": "Enter the price per unit.", "min_value": "Enter a price above 0.",
        "max_digits": "This price is too big.", "max_whole_digits": "This price is too big.",
        "max_decimal_places": "Use at most 2 decimal places in the price."})
    low = serializers.IntegerField(min_value=0, max_value=MAX_UNITS, error_messages={"required": "Enter the low stock limit.", "invalid": "Enter the low stock limit.", "min_value": "Enter the low stock limit.", "max_value": "This low stock limit is too big."})

    def validate_name(self, value):
        return " ".join(value.split())

    def validate_company(self, value):
        return " ".join(value.split())

    def validate_dealerId(self, value):
        if not value:
            return None
        try:
            return Dealer.objects.get(pk=int(value))
        except (Dealer.DoesNotExist, ValueError):
            raise serializers.ValidationError("Choose a dealer from the list.")

    def validate(self, data):
        words = " ".join(str(data.get("typeOther") or "").split())
        if data["type"] == Medicine.Type.OTHER:
            if not words or len(words) > MAX_TYPE_TEXT:
                raise serializers.ValidationError({"typeOther": OTHER_TYPE_MESSAGE})
            data["typeOther"] = words
        else:
            data["typeOther"] = ""  # only "Other" has words of its own
        same = Medicine.objects.filter(is_active=True, name__iexact=data["name"], company__iexact=data["company"])
        if self.instance is not None:
            same = same.exclude(pk=self.instance.pk)
        if same.exists():
            raise serializers.ValidationError({"name": "This medicine is already in the list."})
        return data


def check_not_too_old(value, label):
    """Raise a plain message if `value` (a date) is more than MAX_AGE_YEARS years in the past."""
    if value < timezone.localdate() - timedelta(days=365 * MAX_AGE_YEARS):
        raise serializers.ValidationError(f"{label} is too far in the past. Check the year.")
    return value


def _month_date(value, message):
    """Accepts "2027-02" (a month picker) or "2027-02-28" and returns the last day of that month."""
    try:
        return end_of_month(value)
    except (ValueError, IndexError, TypeError):
        raise serializers.ValidationError(message)


class PurchaseItemSerializer(serializers.Serializer):
    medId = serializers.CharField(error_messages={"required": "Pick a medicine from the list."})
    qty = serializers.IntegerField(min_value=1, max_value=MAX_UNITS, error_messages={"required": "Enter quantity and buy price.", "invalid": "Quantity must be a whole number.", "min_value": "Enter quantity and buy price.", "max_value": "This quantity is too big. Check it."})
    buy = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0, error_messages={"required": "Enter quantity and buy price.", "invalid": "Enter quantity and buy price.", "min_value": "Enter quantity and buy price."})
    batch = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")
    mfg = serializers.CharField(required=False, allow_blank=True, default="")
    exp = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_medId(self, value):
        try:
            return Medicine.objects.get(pk=int(value), is_active=True)
        except (Medicine.DoesNotExist, ValueError):
            raise serializers.ValidationError("Pick a medicine from the list.")


def check_batch_fields(batch_no, mfg_text, exp_text, today=None):
    """Shared by Stock In (received) and Mark Received. Returns (batch_no, mfg date or None, expiry date)."""
    today = today or timezone.localdate()
    batch_no = (batch_no or "").strip()
    if not batch_no or not exp_text:
        raise serializers.ValidationError("Enter the batch no. and expiry month.")
    if len(batch_no) > 50:  # the database column holds 50 characters
        raise serializers.ValidationError("Batch no. is too long (50 characters at most).")
    expiry = _month_date(exp_text, "Enter a valid expiry month.")
    if expiry < today:
        raise serializers.ValidationError("This expiry date has already passed.")
    mfg = None
    if mfg_text:
        mfg = _month_date(mfg_text, "Enter a valid manufacturing month.")
        if mfg > end_of_month(today):
            raise serializers.ValidationError("Mfg month cannot be in the future.")
        if mfg > expiry:
            raise serializers.ValidationError("Mfg month cannot be after the expiry month.")
    return batch_no, mfg, expiry


class PurchaseCreateSerializer(serializers.Serializer):
    dealerId = serializers.CharField(error_messages={"required": "Select the dealer.", "blank": "Select the dealer."})
    billNo = serializers.CharField(max_length=50, error_messages={"required": "Enter the dealer's bill no.", "blank": "Enter the dealer's bill no."})
    date = serializers.DateField(error_messages={"required": "Enter the bill date.", "invalid": "Enter a valid bill date."})
    status = serializers.ChoiceField(choices=Purchase.Status.values, default=Purchase.Status.RECEIVED)
    expected = serializers.DateField(required=False, allow_null=True, default=None)
    items = PurchaseItemSerializer(many=True, error_messages={"required": "Add at least one medicine.", "empty": "Add at least one medicine."})

    def validate_dealerId(self, value):
        try:
            return Dealer.objects.get(pk=int(value))
        except (Dealer.DoesNotExist, ValueError):
            raise serializers.ValidationError("Select the dealer.")

    def validate_billNo(self, value):
        return value.strip()

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Bill date cannot be in the future.")
        return check_not_too_old(value, "Bill date")

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("Add at least one medicine.")
        if len(items) > MAX_LINES_PER_PURCHASE:
            raise serializers.ValidationError(
                f"A dealer bill can have at most {MAX_LINES_PER_PURCHASE} medicine lines. "
                f"This one has {len(items)}. Split it into two bills."
            )
        return items

    def validate(self, data):
        if data["status"] == Purchase.Status.PENDING:
            if not data["expected"]:
                raise serializers.ValidationError({"expected": "Enter the expected date."})
        else:
            # Received: every line needs its batch and expiry now.
            seen = set()
            for item in data["items"]:
                item["batch"], item["mfg"], item["exp"] = check_batch_fields(item["batch"], item["mfg"], item["exp"])
                key = (item["medId"].pk, item["batch"].lower())
                if key in seen:
                    raise serializers.ValidationError(f"{item['medId'].name}: batch {item['batch']} is entered twice.")
                seen.add(key)
        if Purchase.objects.filter(dealer=data["dealerId"], bill_no__iexact=data["billNo"]).exists():
            raise serializers.ValidationError(
                f"Bill no. {data['billNo']} from {data['dealerId'].name} is already saved. Check Dealers & Purchases.")
        return data


class PaymentSerializer(serializers.Serializer):
    """Record a payment to a dealer for one dealer bill."""

    amount = serializers.DecimalField(max_digits=12, decimal_places=2, error_messages={
        "required": "Enter the amount paid.", "invalid": "Enter the amount paid."})
    date = serializers.DateField(error_messages={"required": "Enter the payment date.", "invalid": "Enter a valid payment date."})
    mode = serializers.ChoiceField(choices=Payment.Mode.values, error_messages={
        "required": "Choose how it was paid.", "invalid_choice": "Choose how it was paid."})
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Enter the amount paid.")
        return value

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Payment date cannot be in the future.")
        return check_not_too_old(value, "Payment date")


class ReceiveSerializer(serializers.Serializer):
    """Mark a pending order received: one {batch, mfg, exp} per line, in the same order as the order's items."""

    items = serializers.ListField(child=serializers.DictField(), allow_empty=False,
                                  error_messages={"required": "Enter the batch no. and expiry month for every medicine."})
    # The date printed on the dealer's bill. Empty means today.
    date = serializers.DateField(required=False, allow_null=True, default=None,
                                 error_messages={"invalid": "Enter a valid bill date."})

    def validate_date(self, value):
        if value and value > timezone.localdate():
            raise serializers.ValidationError("Bill date cannot be in the future.")
        return check_not_too_old(value, "Bill date") if value else value
