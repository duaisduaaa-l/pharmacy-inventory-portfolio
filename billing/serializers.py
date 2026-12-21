"""Input checks and the JSON shape of a bill.

JSON field names match the front-end demo (no, ts, patient, items[].alloc ...).
"""
from collections.abc import Mapping

from rest_framework import serializers

from accounts.serializers import PhoneField
from inventory.models import Medicine

from .models import Bill

# The screens use "cancel_req" for a bill waiting for the Owner's answer.
STATUS_OUT = {Bill.Status.PAID: "paid", Bill.Status.CANCEL_REQUESTED: "cancel_req", Bill.Status.CANCELLED: "cancelled"}


def bill_json(bill):
    """Use with bills loaded through `bill_queryset()` (services.py), so this makes no extra queries."""
    return {
        "id": str(bill.pk),
        "no": bill.number,
        "system": bill.system,
        # what is printed at the top of this bill (copied from the store's details when the bill was saved)
        "store": bill.store_name, "storePhone": bill.store_phone, "storeAddress": bill.store_address,
        "storeLicence": bill.store_licence, "storeGstin": bill.store_gstin, "storeFooter": bill.store_footer,
        "ts": int(bill.created_at.timestamp() * 1000),
        "patient": bill.patient_name,
        "age": "" if bill.patient_age is None else str(bill.patient_age),
        "address": bill.patient_address,
        "phone": bill.patient_phone,
        "items": [
            {
                "medId": str(item.medicine_id), "name": item.medicine_name, "company": item.company,
                "qty": item.qty, "price": float(item.price),
                # which batches this line was taken from (first expiry first)
                "alloc": [
                    {"batchId": str(a.batch_id), "batch": a.batch.batch_no, "exp": a.batch.expiry.isoformat(), "qty": a.qty}
                    for a in item.allocations.all()
                ],
            }
            for item in bill.items.all()
        ],
        "total": float(bill.total),
        "byId": str(bill.created_by_id) if bill.created_by_id else "",
        "by": bill.created_by_name,
        "role": bill.created_by.get_role_display() if bill.created_by else "",
        "status": STATUS_OUT[bill.status],
        "reason": bill.cancel_reason,
    }


class BillLineSerializer(serializers.Serializer):
    medId = serializers.CharField(error_messages={"required": "Pick a medicine from the list first."})
    qty = serializers.IntegerField(min_value=1, error_messages={
        "required": "Enter a quantity of 1 or more.", "invalid": "Quantity must be a whole number, like 2 or 3.",
        "min_value": "Enter a quantity of 1 or more."})
    # The price the screen showed. If the Owner changed the price meanwhile, the save is refused
    # instead of silently billing a different amount.
    price = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True, default=None)

    def validate_medId(self, value):
        try:
            return Medicine.objects.get(pk=int(value))
        except (Medicine.DoesNotExist, ValueError):
            raise serializers.ValidationError("Pick a medicine from the list first.")


class BillCreateSerializer(serializers.Serializer):
    patient = serializers.CharField(max_length=100, error_messages={
        "required": "Enter the patient's name.", "blank": "Enter the patient's name."})
    age = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=0, max_value=120, error_messages={
        "invalid": "Enter age in years (0 to 120), or leave it empty.",
        "min_value": "Enter age in years (0 to 120), or leave it empty.",
        "max_value": "Enter age in years (0 to 120), or leave it empty."})
    address = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    items = BillLineSerializer(many=True, error_messages={"required": "Add at least one medicine."})

    def to_internal_value(self, data):
        # An empty age box arrives as "": treat it as "not given".
        if isinstance(data, Mapping) and data.get("age") == "":  # (a list or text body is refused by DRF with a 400)
            data = data.copy()
            data["age"] = None
        return super().to_internal_value(data)

    def validate_phone(self, value):
        if not value.strip():
            return ""
        return PhoneField(error_messages={"bad_phone": "Enter a 10-digit phone number, or leave phone empty."}).run_validation(value)

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("Add at least one medicine.")
        seen = set()
        for line in items:
            if line["medId"].pk in seen:
                raise serializers.ValidationError(f"{line['medId'].name} is on the bill twice. Keep one line for it.")
            seen.add(line["medId"].pk)
        return items


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
