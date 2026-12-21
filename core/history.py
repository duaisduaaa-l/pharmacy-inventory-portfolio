"""Delete history (Owner only): old bills, activity log lines and dealer purchases, chosen by period.

What is NEVER touched: current stock (batches keep their quantity), pending orders, the bill number
counter (so a bill number is never used twice, even after all bills are deleted), and dealer bills that still have
money due (unpaid or only part paid): deleting those would make what the store owes a dealer disappear.
"""
import calendar
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from billing.models import Bill
from inventory.models import Purchase

from .activity import log_activity
from .models import ActivityLog
from .utils import fmt_date

WHAT = ("bills", "activity", "purchases", "all")
WHEN = ("3", "6", "12", "range", "ever")
MONEY = DecimalField(max_digits=16, decimal_places=2)


def bills_with_money_due():
    """Ids of received dealer bills that are not fully paid yet (unpaid or part paid)."""
    return (Purchase.objects.filter(status=Purchase.Status.RECEIVED)
            .annotate(bill_total=Coalesce(Sum(ExpressionWrapper(F("items__qty") * F("items__buy_price"), output_field=MONEY)),
                                          Value(Decimal("0"), output_field=MONEY)))
            .filter(amount_paid__lt=F("bill_total")).values("pk"))


def months_ago(day, months):
    """The same day number `months` months back (the last day of that month if it does not exist)."""
    index = day.year * 12 + (day.month - 1) - months
    year, month = divmod(index, 12)
    month += 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def period(when, start=None, end=None):
    """Turn the choice into (label, first day, last day). A missing day means "no limit on that side"."""
    if when not in WHEN:
        raise ValidationError("Choose which period to delete.")
    if when == "ever":
        return "all time", None, None
    if when == "range":
        if not start or not end:
            raise ValidationError("Pick both From and To dates")
        if start > end:
            raise ValidationError("From date must be before To date")
        return f"{fmt_date(start)} to {fmt_date(end)}", start, end
    cutoff = months_ago(timezone.localdate(), int(when))
    return f"older than {'1 year' if when == '12' else when + ' months'}", None, cutoff - timedelta(days=1)


def _between(queryset, field, start, end):
    if start:
        queryset = queryset.filter(**{f"{field}__gte": start})
    if end:
        queryset = queryset.filter(**{f"{field}__lte": end})
    return queryset


def selection(what, when, start=None, end=None):
    """The rows a deletion would remove: {"label", "bills", "activity", "purchases"} (querysets), plus "keptUnpaid":
    the dealer bills in the period that are NOT removed because money is still due on them.
    Only received dealer bills count as purchases; pending orders are never included."""
    if what not in WHAT:
        raise ValidationError("Choose what to delete.")
    label, first, last = period(when, start, end)
    everything = what == "all"
    nothing = Bill.objects.none()
    wants_purchases = everything or what == "purchases"
    received = _between(Purchase.objects.filter(status=Purchase.Status.RECEIVED), "bill_date", first, last)
    return {
        "label": label,
        "bills": _between(Bill.objects.all(), "created_at__date", first, last) if everything or what == "bills" else nothing,
        "activity": _between(ActivityLog.objects.all(), "time__date", first, last) if everything or what == "activity" else ActivityLog.objects.none(),
        "purchases": received.exclude(pk__in=bills_with_money_due()) if wants_purchases else Purchase.objects.none(),
        "keptUnpaid": received.filter(pk__in=bills_with_money_due()) if wants_purchases else Purchase.objects.none(),
    }


def counts(chosen):
    return {"bills": chosen["bills"].count(), "activity": chosen["activity"].count(), "purchases": chosen["purchases"].count(),
            "keptUnpaid": chosen["keptUnpaid"].count()}


def kept_note(n):
    """"2 dealer bills with money still due were kept." (empty when none were kept)"""
    kept = n["keptUnpaid"]
    if not kept:
        return ""
    return f"{kept} dealer bill{'' if kept == 1 else 's'} with money still due {'was' if kept == 1 else 'were'} kept."


def _describe(n):
    parts = []
    if n["bills"]:
        parts.append(f"{n['bills']} bill{'' if n['bills'] == 1 else 's'}")
    if n["activity"]:
        parts.append(f"{n['activity']} activity {'entry' if n['activity'] == 1 else 'entries'}")
    if n["purchases"]:
        parts.append(f"{n['purchases']} dealer purchase{'' if n['purchases'] == 1 else 's'}")
    return ", ".join(parts)


@transaction.atomic
def delete_history(owner, what, when, start=None, end=None):
    """Delete the chosen history in one transaction, then write the "History deleted" log line
    (written AFTER, so it is never deleted by the deletion it records)."""
    chosen = selection(what, when, start, end)
    n = counts(chosen)
    if not (n["bills"] or n["activity"] or n["purchases"]):
        raise ValidationError(f"Nothing to delete for {chosen['label']}." + (f" {kept_note(n)}" if n["keptUnpaid"] else ""))
    chosen["bills"].delete()  # lines and batch links go with the bill; stock is not changed
    chosen["purchases"].delete()  # lines and payments go with it; batches stay (their purchase link is just emptied)
    chosen["activity"].delete()
    log_activity(owner, ActivityLog.Action.HISTORY_DELETED,
                 f"Deleted {_describe(n)} ({chosen['label']})" + (f". {kept_note(n)}" if n["keptUnpaid"] else ""), warn=True)
    return {"label": chosen["label"], **n, "keptNote": kept_note(n)}


def describe(n):
    return _describe(n)
