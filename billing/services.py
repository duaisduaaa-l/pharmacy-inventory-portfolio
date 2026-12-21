"""Bill rules: saving a bill (FEFO, all-or-nothing) and the cancel flow (stock goes back to the same batches).

Every function here runs in ONE database transaction and locks the rows it changes
(select_for_update on PostgreSQL), so two people working at the same moment can never
sell the same units twice or cancel the same bill twice.
"""
import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import CharField, Count, Q, Sum
from django.db.models.functions import Cast, TruncDate
from django.utils import timezone

from core.activity import log_activity
from core.models import STORE_LABEL, SYSTEM_ORDER, ActivityLog, StoreSettings, System
from inventory.models import Batch, Medicine

from .models import Bill, BillItem, BillItemBatch, BillNumberCounter

Action = ActivityLog.Action


def bill_queryset():
    """Bills with everything bill_json() needs already loaded (avoids one query per line)."""
    return Bill.objects.select_related("created_by").prefetch_related("items__allocations__batch")


def start_of_today():
    """Midnight today in the store's time zone (Asia/Kolkata)."""
    return timezone.make_aware(datetime.combine(timezone.localdate(), time.min))


def bills_visible_to(user):
    """The Owner sees every bill. A Receptionist sees only today's bills."""
    queryset = bill_queryset()
    if not user.is_owner:
        queryset = queryset.filter(created_at__gte=start_of_today())
    return queryset


# A search that starts with the name of a store: the store, then (maybe) a bill number.
STORE_AND_NUMBER = re.compile(
    r"^(?P<store>" + "|".join(sorted({re.escape(w) for s in System for w in (STORE_LABEL[s], s.value)}, key=len, reverse=True))
    + r")\s*#?\s*(?P<number>\d*)$", re.IGNORECASE)

# What the screens call each status in a filter.
STATUS_FILTER = {"paid": Bill.Status.PAID, "cancel_req": Bill.Status.CANCEL_REQUESTED,
                 "cancel_requested": Bill.Status.CANCEL_REQUESTED, "cancelled": Bill.Status.CANCELLED}


def filter_bills(queryset, q="", status="", when="", start=None, end=None, day=None, system=""):
    """Search and filters used by Bills History. All of them are optional.

    q      : part of the bill number, patient name or patient phone. "Pharmacy #1001" (a store, then its number) also works
    status : paid / cancel_req / cancelled
    when   : "today" or "7" (the last 7 days)
    start, end, day : dates in the store's time zone
    system : Homeopathic / Ayurvedic / Allopathic / Electrohomeopathic (the store the bill was printed under); anything else means "all"
    """
    q = (q or "").strip()
    named = STORE_AND_NUMBER.match(q)  # "Pharmacy #1001", "homeopathic 1004", or just "Pharmacy"
    if named:
        system = next(s for s in System.values if STORE_LABEL[s].lower() == named["store"].lower() or s.lower() == named["store"].lower())
        q = named["number"] or ""
    if q:
        queryset = queryset.annotate(number_text=Cast("number", CharField())).filter(
            Q(number_text__contains=q.lstrip("#")) | Q(patient_name__icontains=q) | Q(patient_phone__icontains=q))
    if status in STATUS_FILTER:
        queryset = queryset.filter(status=STATUS_FILTER[status])
    if system in System.values:
        queryset = queryset.filter(system=system)
    if when == "today":
        queryset = queryset.filter(created_at__gte=start_of_today())
    elif when == "7":
        queryset = queryset.filter(created_at__gte=timezone.now() - timedelta(days=7))
    if start:
        queryset = queryset.filter(created_at__date__gte=start)
    if end:
        queryset = queryset.filter(created_at__date__lte=end)
    if day:
        queryset = queryset.filter(created_at__date=day)
    return queryset


def bills_summary(queryset):
    """Bills History tree: Year -> Month -> Date, each with the number of bills, the money total
    (cancelled bills are not counted in the money) and how many cancel requests are waiting."""
    rows = (queryset.order_by().annotate(day=TruncDate("created_at")).values("day").annotate(
        count=Count("id"), total=Sum("total", filter=~Q(status=Bill.Status.CANCELLED)),
        requests=Count("id", filter=Q(status=Bill.Status.CANCEL_REQUESTED))).order_by("-day"))
    years = {}
    for row in rows:
        day = row["day"]
        entry = {"count": row["count"], "total": float(row["total"] or 0), "requests": row["requests"]}
        year = years.setdefault(day.year, {"year": day.year, "months": {}, "count": 0, "total": 0.0, "requests": 0})
        month = year["months"].setdefault(day.month, {"month": day.month, "days": [], "count": 0, "total": 0.0, "requests": 0})
        month["days"].append({"date": day.isoformat(), **entry})
        for node in (year, month):
            node["count"] += entry["count"]
            node["total"] += entry["total"]
            node["requests"] += entry["requests"]
    return [{**y, "months": [y["months"][m] for m in sorted(y["months"], reverse=True)]}
            for y in sorted(years.values(), key=lambda y: -y["year"])]


def plan_fefo(medicine, qty, batches):
    """First-Expiry-First-Out. `batches` are the medicine's sellable batches, earliest expiry first.
    Returns [(batch, units to take), ...]. One bill line can use several batches."""
    need, plan = qty, []
    for batch in batches:
        if need == 0:
            break
        take = min(batch.qty_left, need)
        plan.append((batch, take))
        need -= take
    if need > 0:
        available = qty - need
        raise ValidationError(f"Not enough stock for {medicine.name} now. Only {available} left.")
    return plan


@transaction.atomic
def create_bills(user, data):
    """Save a cart. `data` is the checked data from BillCreateSerializer. Returns a list of bills, in the order of SYSTEM_ORDER.

    A bill holds the medicines of ONE system (Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic) and is printed
    under that store's name, address and licence number. A cart with medicines of more than one system is split
    automatically: one bill per system, each with the next number of its own store's series, in the same patient's name.

    In one transaction: lock the batches, check the stock again, take the units (FEFO), take the next bill numbers,
    create the bills with their lines and batch links, write the activity log.
    If anything fails, nothing is saved: no bill, no stock taken, and no bill number is used up.
    """
    lines = data["items"]
    medicine_ids = [line["medId"].pk for line in lines]

    # Lock every sellable batch of these medicines. Always in id order, so two saves cannot deadlock.
    # Expired batches and batches taken off the shelf are never sold.
    locked = (
        Batch.objects.select_for_update()
        .filter(medicine_id__in=medicine_ids, removed=False, qty_left__gt=0, expiry__gte=timezone.localdate())
        .order_by("id")
    )
    sellable = defaultdict(list)
    for batch in locked:
        sellable[batch.medicine_id].append(batch)
    for batches in sellable.values():
        batches.sort(key=lambda b: (b.expiry, b.id))  # first expiry first

    # Read the medicines again inside the transaction: the price on the bill is ALWAYS the server's price.
    medicines = {m.pk: m for m in Medicine.objects.filter(pk__in=medicine_ids)}
    by_system = defaultdict(list)  # system -> [(medicine, qty, plan)], lines in the order they were added
    for line in lines:
        medicine = medicines[line["medId"].pk]
        if not medicine.is_active:
            raise ValidationError(f"{medicine.name} is no longer in the medicine list. Remove it from the bill.")
        if line["price"] is not None and line["price"] != medicine.price:
            raise ValidationError(
                f"The price of {medicine.name} changed to ₹{medicine.price:.2f}. Check the bill and save again.")
        plan = plan_fefo(medicine, line["qty"], sellable[medicine.pk])
        by_system[medicine.system].append((medicine, line["qty"], plan))

    stores = {info.system: info for info in StoreSettings.load().infos()}
    systems = [s for s in SYSTEM_ORDER if s in by_system]
    patient = " ".join(data["patient"].split())
    bills = []
    for system in systems:
        planned = by_system[system]
        total = sum((medicine.price * qty for medicine, qty, _ in planned), Decimal("0"))
        store = stores[system]
        bill = Bill.objects.create(
            number=BillNumberCounter.next_number(system), system=system, store_name=store.name,
            store_phone=store.phone, store_address=store.address, store_licence=store.licence,
            store_gstin=store.gstin, store_footer=store.footer,
            patient_name=patient,
            patient_age=data["age"], patient_address=data["address"].strip(), patient_phone=data["phone"],
            total=total, created_by=user, created_by_name=user.name,
        )
        for medicine, qty, plan in planned:
            item = BillItem.objects.create(
                bill=bill, medicine=medicine, medicine_name=medicine.name, company=medicine.company,
                qty=qty, price=medicine.price,
            )
            for batch, take in plan:
                batch.qty_left -= take
                batch.save(update_fields=["qty_left"])
                BillItemBatch.objects.create(bill_item=item, batch=batch, qty=take)
        count = len(planned)
        split = f" [{system}, bill {len(bills) + 1} of {len(systems)} from one cart]" if len(systems) > 1 else ""
        log_activity(user, Action.BILL_CREATED,
                     f"{bill.ref} for {bill.patient_name}, {count} medicine{'' if count == 1 else 's'}, ₹{total:.2f}{split}")
        bills.append(bill)
    return bills


def _locked_bill(bill_id):
    return Bill.objects.select_for_update().get(pk=bill_id)


@transaction.atomic
def request_cancel(user, bill_id, reason):
    """Staff never delete or cancel bills themselves: they ask the Owner, with a reason."""
    bill = _locked_bill(bill_id)
    reason = reason.strip()
    if not reason:
        raise ValidationError("Choose a reason for cancelling.")
    if bill.status == Bill.Status.CANCELLED:
        raise ValidationError("This bill is already cancelled.")
    if bill.status == Bill.Status.CANCEL_REQUESTED:
        raise ValidationError("A cancel request for this bill is already waiting for the Owner.")
    bill.status = Bill.Status.CANCEL_REQUESTED
    bill.cancel_reason = reason
    bill.save(update_fields=["status", "cancel_reason"])
    log_activity(user, Action.CANCEL_REQUEST,
                 f"Asked to cancel {bill.ref} (₹{bill.total:.2f}): {reason}", warn=True)
    return bill


@transaction.atomic
def cancel_bill(owner, bill_id, reason=""):
    """Owner cancels a bill: either answers "Yes, cancel bill" to a request, or cancels a paid bill directly
    (then a reason is needed). Every unit goes back to the SAME batch it was taken from."""
    bill = _locked_bill(bill_id)
    if bill.status == Bill.Status.CANCELLED:
        raise ValidationError("This bill is already cancelled.")
    approving_request = bill.status == Bill.Status.CANCEL_REQUESTED
    reason = reason.strip()
    if not approving_request:
        if not reason:
            raise ValidationError("Choose a reason for cancelling.")
        bill.cancel_reason = reason

    allocations = list(BillItemBatch.objects.filter(bill_item__bill=bill))
    batches = {b.pk: b for b in Batch.objects.select_for_update().filter(
        pk__in={a.batch_id for a in allocations}).order_by("id")}
    for allocation in allocations:
        batches[allocation.batch_id].qty_left += allocation.qty
    for batch in batches.values():
        batch.save(update_fields=["qty_left"])

    bill.status = Bill.Status.CANCELLED
    bill.save(update_fields=["status", "cancel_reason"])
    detail = (f"Approved cancel for {bill.ref}. Stock returned" if approving_request
              else f"{bill.ref} cancelled ({bill.cancel_reason}). Stock returned")
    log_activity(owner, Action.BILL_CANCELLED, detail, warn=True)
    return bill


@transaction.atomic
def keep_bill(owner, bill_id):
    """Owner answers "No, keep bill": the bill goes back to Paid and stock is not touched."""
    bill = _locked_bill(bill_id)
    if bill.status != Bill.Status.CANCEL_REQUESTED:
        raise ValidationError("There is no cancel request waiting on this bill.")
    bill.status = Bill.Status.PAID
    bill.cancel_reason = ""
    bill.save(update_fields=["status", "cancel_reason"])
    log_activity(owner, Action.CANCEL_REJECTED, f"Cancel request for {bill.ref} rejected")
    return bill
