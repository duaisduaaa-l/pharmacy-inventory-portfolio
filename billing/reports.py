"""Numbers for the Dashboard and the Reports screen. Owner only (checked in the views).

Rules used everywhere:
- Cancelled bills are never counted. A bill with a pending cancel request still counts (it is Paid until the Owner agrees).
- Days are store days (Asia/Kolkata), not UTC days.
- Profit = what the patient paid minus what the batch cost (the buy price is saved per batch, and every bill line
  remembers which batches it took units from).
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Max, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.activity_api import activity_json
from core.models import SYSTEM_ORDER, ActivityLog, StoreSettings, store_label
from inventory.models import Dealer, Purchase

from .models import Bill, BillItem, BillItemBatch

MONEY = DecimalField(max_digits=16, decimal_places=2)
ZERO = Decimal("0")


def counted_bills(start, end, system=None):
    """Bills that count as sales between two dates (both included). `system`: only the bills of that store; None: all stores."""
    bills = Bill.objects.exclude(status=Bill.Status.CANCELLED).filter(created_at__date__gte=start, created_at__date__lte=end)
    return bills.filter(system=system) if system else bills


def sales_total(start, end, system=None):
    data = counted_bills(start, end, system).aggregate(total=Sum("total"), count=Count("id"))
    return data["total"] or ZERO, data["count"]


def stores_shown(system):
    """The stores a report lists: all four, or only the chosen one."""
    return [s for s in SYSTEM_ORDER if not system or s == system]


def overview(system=None):
    """Dashboard numbers: today, this month, the last 7 days and cancel requests waiting for the Owner.
    `system` (a store) limits all the sales numbers, the week and the cancel requests to that store; `byStore` lists the
    stores shown: all four with All stores, only that one when a store is chosen."""
    today = timezone.localdate()
    month_start = today.replace(day=1)
    today_sales, today_bills = sales_total(today, today, system)
    month_sales, month_bills = sales_total(month_start, today, system)
    by_day = {
        row["day"]: row["sales"]
        for row in counted_bills(today - timedelta(days=6), today, system)
        .annotate(day=TruncDate("created_at")).values("day").annotate(sales=Sum("total"))
    }
    today_by = {r["system"]: r for r in counted_bills(today, today).order_by().values("system").annotate(sales=Sum("total"), count=Count("id"))}
    month_by = {r["system"]: r for r in counted_bills(month_start, today).order_by().values("system").annotate(sales=Sum("total"), count=Count("id"))}
    names = {info.system: info.name for info in StoreSettings.load().infos()}
    by_store = [
        {"system": s.value, "label": store_label(s), "store": names[s],
         "todaySales": float(today_by.get(s, {}).get("sales") or ZERO), "todayBills": today_by.get(s, {}).get("count", 0),
         "monthSales": float(month_by.get(s, {}).get("sales") or ZERO), "monthBills": month_by.get(s, {}).get("count", 0)}
        for s in stores_shown(system)
    ]
    week = [{"date": (today - timedelta(days=i)).isoformat(), "sales": float(by_day.get(today - timedelta(days=i), ZERO))}
            for i in range(6, -1, -1)]
    return {
        "todaySales": float(today_sales), "todayBills": today_bills,
        "monthSales": float(month_sales), "monthBills": month_bills,
        "week": week, "store": system or "", "byStore": by_store,
        "cancelRequests": Bill.objects.filter(status=Bill.Status.CANCEL_REQUESTED, **({"system": system} if system else {})).count(),
        "recentActivity": [activity_json(a) for a in ActivityLog.objects.all()[:5]],
    }


def sales_report(start, end, system=None):
    """Sales between two dates: totals, profit, sales per day, top medicines, and the period before for comparison.
    `system` (a store) limits everything to that store, `bySystem` included (one row); None is all stores (four rows)."""
    bills = counted_bills(start, end, system)
    totals = bills.aggregate(sales=Sum("total"), count=Count("id"))
    sales, count = totals["sales"] or ZERO, totals["count"]
    units = BillItem.objects.filter(bill__in=bills).aggregate(n=Sum("qty"))["n"] or 0

    # Profit: for every unit sold, selling price minus the buy price of the batch it came from.
    profit = BillItemBatch.objects.filter(bill_item__bill__in=bills).aggregate(
        p=Sum(ExpressionWrapper(F("qty") * (F("bill_item__price") - F("batch__buy_price")), output_field=MONEY))
    )["p"] or ZERO

    by_day = [
        {"date": row["day"].isoformat(), "sales": float(row["sales"])}
        for row in bills.annotate(day=TruncDate("created_at")).values("day").annotate(sales=Sum("total")).order_by("day")
    ]
    top = [
        {"medId": str(row["medicine_id"]), "name": row["name"], "company": row["company"], "system": row["system"],
         "units": row["units"], "amount": float(row["amount"])}
        for row in BillItem.objects.filter(bill__in=bills).values("medicine_id")
        .annotate(name=Max("medicine_name"), company=Max("company"), system=Max("bill__system"), units=Sum("qty"),
                  amount=Sum(ExpressionWrapper(F("qty") * F("price"), output_field=MONEY)))
        .order_by("-amount", "name")[:10]
    ]

    # Sales per store (system): one row for each store shown, also when a store sold nothing.
    sales_by = {r["system"]: r for r in bills.order_by().values("system").annotate(sales=Sum("total"), count=Count("id"))}
    units_by = {r["bill__system"]: r["n"] for r in
                BillItem.objects.filter(bill__in=bills).order_by().values("bill__system").annotate(n=Sum("qty"))}
    profit_by = {r["bill_item__bill__system"]: r["p"] for r in
                 BillItemBatch.objects.filter(bill_item__bill__in=bills).order_by().values("bill_item__bill__system").annotate(
                     p=Sum(ExpressionWrapper(F("qty") * (F("bill_item__price") - F("batch__buy_price")), output_field=MONEY)))}
    names = {info.system: info.name for info in StoreSettings.load().infos()}
    by_system = [
        {"system": s.value, "store": names[s], "sales": float(sales_by.get(s, {}).get("sales") or ZERO),
         "bills": sales_by.get(s, {}).get("count", 0), "units": units_by.get(s) or 0, "profit": float(profit_by.get(s) or ZERO)}
        for s in stores_shown(system)
    ]

    length = (end - start).days + 1
    previous_end = start - timedelta(days=1)
    previous_sales, _ = sales_total(previous_end - timedelta(days=length - 1), previous_end, system)
    return {
        "from": start.isoformat(), "to": end.isoformat(), "store": system or "",
        "sales": float(sales), "bills": count, "units": units,
        "average": float(sales / count) if count else 0.0,
        "profit": float(profit),
        "previousSales": float(previous_sales),
        "byDay": by_day, "top": top, "bySystem": by_system,
    }


def purchase_totals():
    """Received dealer bills with their total (qty x buy price), for dues and the purchase history."""
    return Purchase.objects.filter(status=Purchase.Status.RECEIVED).annotate(
        bill_total=Sum(ExpressionWrapper(F("items__qty") * F("items__buy_price"), output_field=MONEY)))


def dealer_dues():
    """Per dealer: how much was bought, how much is paid, how much is still due (received bills only)."""
    rows = {d.pk: {"id": str(d.pk), "name": d.name, "phone": d.phone, "contact": d.contact_person,
                   "total": ZERO, "paid": ZERO, "deliveries": 0} for d in Dealer.objects.all()}
    for purchase in purchase_totals():
        total = purchase.bill_total or ZERO
        row = rows[purchase.dealer_id]
        row["total"] += total
        row["paid"] += min(purchase.amount_paid, total)
        row["deliveries"] += 1
    result = []
    for row in rows.values():
        row["due"] = row["total"] - row["paid"]
        result.append({**row, "total": float(row["total"]), "paid": float(row["paid"]), "due": float(row["due"])})
    return {
        "dealers": result,
        "total": sum(r["total"] for r in result), "paid": sum(r["paid"] for r in result), "due": sum(r["due"] for r in result),
    }
