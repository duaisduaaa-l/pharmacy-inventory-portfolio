"""Business rules for stock: saving a dealer bill, receiving an order, deleting a medicine,
removing expired stock. All of them run in ONE database transaction, so nothing is half-saved."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError as FieldError

from core.activity import log_activity
from core.models import ActivityLog
from core.utils import fmt_date

from .models import Batch, Purchase, PurchaseItem
from .serializers import check_batch_fields

Action = ActivityLog.Action


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _make_batch(item, purchase):
    """Create the stock batch for one received purchase line. Same batch no. twice for a medicine is refused."""
    try:
        with transaction.atomic():
            return Batch.objects.create(
                medicine=item.medicine, batch_no=item.batch_no, mfg=item.mfg, expiry=item.expiry,
                qty_left=item.qty, buy_price=item.buy_price, dealer=purchase.dealer, purchase=purchase,
            )
    except IntegrityError:
        raise ValidationError(f"{item.medicine.name}: batch {item.batch_no} is already in stock.")


@transaction.atomic
def create_purchase(user, data):
    """Stock In. `data` is the checked data from PurchaseCreateSerializer.
    Received: batches are added to stock now. Pending: only the order is saved."""
    received = data["status"] == Purchase.Status.RECEIVED
    purchase = Purchase.objects.create(
        dealer=data["dealerId"], bill_no=data["billNo"], bill_date=data["date"], status=data["status"],
        expected_date=None if received else data["expected"], created_by=user,
        received_at=timezone.now() if received else None,
    )
    for line in data["items"]:
        item = PurchaseItem.objects.create(
            purchase=purchase, medicine=line["medId"], qty=line["qty"], buy_price=line["buy"],
            batch_no=line["batch"] if received else "", mfg=line["mfg"] if received else None,
            expiry=line["exp"] if received else None,
        )
        if received:
            _make_batch(item, purchase)
    count = len(data["items"])
    if received:
        log_activity(user, Action.STOCK_ADDED,
                     f"{purchase.bill_no} from {purchase.dealer.name}, {_plural(count, 'medicine')} added")
    else:
        log_activity(user, Action.ORDER_PLACED,
                     f"{purchase.bill_no} ordered from {purchase.dealer.name}, expected {fmt_date(purchase.expected_date)}")
    return purchase


@transaction.atomic
def receive_purchase(user, purchase_id, rows, bill_date=None):
    """Mark a pending order received. `rows` has one {batch, mfg, exp} per order line (same order as the lines).
    `bill_date` is the date on the dealer's bill (today if not given)."""
    purchase = Purchase.objects.select_for_update().select_related("dealer").get(pk=purchase_id)
    if purchase.status != Purchase.Status.PENDING:
        raise ValidationError("This order is already received.")
    items = list(purchase.items.select_related("medicine").order_by("id"))
    if len(rows) != len(items):
        raise ValidationError("Enter the batch no. and expiry month for every medicine.")
    seen = set()
    for item, row in zip(items, rows):
        try:
            batch_no, mfg, expiry = check_batch_fields(row.get("batch"), row.get("mfg") or "", row.get("exp"))
        except FieldError as error:  # the shared batch checks raise DRF errors; show one plain message
            message = str(error.detail[0]) if isinstance(error.detail, list) and error.detail else "Check the batch no. and expiry month."
            if "passed" in message:
                message = "One of these expiry months has already passed. Check the dates."
            raise ValidationError(message)
        key = (item.medicine_id, batch_no.lower())
        if key in seen:
            raise ValidationError(f"{item.medicine.name}: batch {batch_no} is entered twice.")
        seen.add(key)
        item.batch_no, item.mfg, item.expiry = batch_no, mfg, expiry
    for item in items:
        item.save()
        _make_batch(item, purchase)
    purchase.status = Purchase.Status.RECEIVED
    purchase.bill_date = bill_date or timezone.localdate()
    purchase.received_at = timezone.now()
    purchase.save()
    log_activity(user, Action.ORDER_RECEIVED,
                 f"{purchase.bill_no} from {purchase.dealer.name} received, {len(items)} medicines added to stock")
    return purchase


def units_in_stock(medicine):
    return medicine.batches.filter(removed=False).aggregate(n=Sum("qty_left"))["n"] or 0


@transaction.atomic
def delete_medicine(user, medicine):
    """Soft delete: the medicine leaves the list, old bills keep working. Refused while stock is left."""
    stock = units_in_stock(medicine)
    if stock > 0:
        raise ValidationError(
            f"{medicine.name} still has {stock} units in stock. Sell or remove the stock first.")
    if PurchaseItem.objects.filter(medicine=medicine, purchase__status=Purchase.Status.PENDING).exists():
        raise ValidationError(f"{medicine.name} is in a pending order. Receive or remove that order first.")
    medicine.is_active = False
    medicine.save(update_fields=["is_active"])
    log_activity(user, Action.MEDICINE_DELETED, f"{medicine.name} removed from medicine list", warn=True)


@transaction.atomic
def remove_expired_batch(user, batch_id):
    """Take an expired batch off the shelf. Its units stop counting as stock; the record stays."""
    batch = Batch.objects.select_for_update().select_related("medicine").get(pk=batch_id)
    if batch.removed or batch.qty_left <= 0:
        raise ValidationError("This batch has no stock left to remove.")
    if not batch.is_expired:
        raise ValidationError("Only expired batches can be removed.")
    batch.removed = True
    batch.save(update_fields=["removed"])
    log_activity(user, Action.EXPIRED_STOCK_REMOVED,
                 f"{batch.medicine.name}, batch {batch.batch_no}: {batch.qty_left} expired units removed from stock",
                 warn=True)
    return batch
