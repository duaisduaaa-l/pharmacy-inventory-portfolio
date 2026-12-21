"""Dealers, medicines, batches, Stock In and pending orders.

Who can do what (checked here on the server):
  everyone logged in : see stock, add a medicine, Stock In, mark an order received
  Owner only         : add a dealer, edit or delete a medicine (including price changes), remove expired stock
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.activity import log_activity
from core.models import ActivityLog
from billing import reports
from core.api import rate_limit
from core.permissions import IsAppUser, IsOwner, can_see_buy_price

from . import services
from .models import Batch, Dealer, Medicine, Purchase
from .serializers import (
    DealerSerializer, MedicineSerializer, PaymentSerializer, PurchaseCreateSerializer, ReceiveSerializer,
    batch_json, dealer_json, medicine_json, purchase_json,
)

Action = ActivityLog.Action


def _pending_orders():
    """Pending orders, for everyone. The full purchase history (and dues) is Owner only: see PurchaseListView."""
    return Purchase.objects.filter(status=Purchase.Status.PENDING).select_related("dealer").prefetch_related("items", "payments")


class StockView(APIView):
    """Everything the stock screens need in one call (the store is small, so this stays fast)."""

    permission_classes = [IsAppUser]

    def get(self, request):
        show_buy = can_see_buy_price(request.user)
        return Response({
            "dealers": [dealer_json(d) for d in Dealer.objects.all()],
            "medicines": [medicine_json(m) for m in Medicine.objects.all()],
            "batches": [batch_json(b, show_buy) for b in Batch.objects.all()],
            "purchases": [purchase_json(p, show_buy) for p in _pending_orders()],
        })


class DealerListCreateView(APIView):
    def get_permissions(self):
        return [IsAppUser()] if self.request.method == "GET" else [IsOwner()]

    def get(self, request):
        return Response({"dealers": [dealer_json(d) for d in Dealer.objects.all()]})

    def post(self, request):
        data = DealerSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        dealer = Dealer.objects.create(name=d["name"], contact_person=d["contact"], phone=d["phone"])
        log_activity(request.user, Action.DEALER_ADDED, f"{dealer.name} added")
        return Response({"dealer": dealer_json(dealer)}, status=status.HTTP_201_CREATED)


class MedicineListCreateView(APIView):
    permission_classes = [IsAppUser]  # a Receptionist may add a medicine (from New Bill / Stock In)

    def get(self, request):
        return Response({"medicines": [medicine_json(m) for m in Medicine.objects.all()]})

    def post(self, request):
        data = MedicineSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        medicine = Medicine.objects.create(
            name=d["name"], company=d["company"], system=d["system"], default_dealer=d["dealerId"], type=d["type"],
            type_other=d["typeOther"], price=d["price"], low_stock_limit=d["low"],
        )
        log_activity(request.user, Action.MEDICINE_ADDED, f"{medicine.name} added to medicine list")
        return Response({"medicine": medicine_json(medicine)}, status=status.HTTP_201_CREATED)


class MedicineDetailView(APIView):
    permission_classes = [IsOwner]  # only the Owner edits or deletes medicines and changes prices

    def get_medicine(self, pk):
        return get_object_or_404(Medicine, pk=pk, is_active=True)

    @transaction.atomic
    def patch(self, request, pk):
        medicine = self.get_medicine(pk)
        data = MedicineSerializer(medicine, data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        old_price, old_system = medicine.price, medicine.system
        medicine.name, medicine.company, medicine.default_dealer = d["name"], d["company"], d["dealerId"]
        medicine.system, medicine.type, medicine.price, medicine.low_stock_limit = d["system"], d["type"], d["price"], d["low"]
        medicine.type_other = d["typeOther"]
        medicine.save()
        if Decimal(old_price) != d["price"]:
            log_activity(request.user, Action.PRICE_CHANGED, f"{medicine.name}: ₹{old_price:.2f} → ₹{d['price']:.2f}", warn=True)
        log_activity(request.user, Action.MEDICINE_EDITED,
                     f"{medicine.name} details updated" + (f" (system {old_system} → {medicine.system})" if old_system != medicine.system else ""))
        return Response({"medicine": medicine_json(medicine)})

    def delete(self, request, pk):
        services.delete_medicine(request.user, self.get_medicine(pk))
        return Response({"detail": "Medicine deleted."})


class MedicineBatchesView(APIView):
    """The Medicine Batches screen: every batch of one medicine, earliest expiry first."""

    permission_classes = [IsAppUser]

    def get(self, request, pk):
        medicine = get_object_or_404(Medicine, pk=pk)
        show_buy = can_see_buy_price(request.user)
        return Response({"batches": [batch_json(b, show_buy) for b in medicine.batches.all()]})


class BatchRemoveView(APIView):
    """Take an expired batch off the shelf. Owner only."""

    permission_classes = [IsOwner]

    def post(self, request, pk):
        get_object_or_404(Batch, pk=pk)
        batch = services.remove_expired_batch(request.user, pk)
        return Response({"batch": batch_json(batch)})


PAY_STATES = ("Paid", "Part paid", "Unpaid")


class PurchaseCreateView(APIView):
    """POST: Stock In, save a dealer bill (Received adds stock now, Pending saves an order). Everyone logged in.
    GET: Dealers & Purchases, the delivery history with search and filters. Owner only."""

    def get_permissions(self):
        return [IsOwner()] if self.request.method == "GET" else [IsAppUser()]

    def get(self, request):
        """Received dealer bills, newest first. Filters: dealer (id), pay (Paid / Part paid / Unpaid), q (dealer bill no.,
        dealer or medicine name). limit (default 200, most 500) and offset. `summary` covers the dealer filter
        (and search) but not the pay filter, like the cards on the screen."""
        rate_limit(request, "purchases-list")
        params = request.query_params
        bills = reports.purchase_totals().select_related("dealer").prefetch_related("items", "payments")
        dealer = params.get("dealer", "")
        if dealer.isdigit():
            bills = bills.filter(dealer_id=int(dealer))
        q = params.get("q", "").strip()
        if q:
            matching = Purchase.objects.filter(
                Q(bill_no__icontains=q) | Q(dealer__name__icontains=q) | Q(items__medicine__name__icontains=q)).values("pk")
            bills = bills.filter(pk__in=matching)

        rows = list(bills.order_by("-bill_date", "-id"))
        totals = [(p, p.bill_total or Decimal("0")) for p in rows]
        summary = {
            "deliveries": len(rows),
            "total": float(sum(t for _, t in totals)),
            "paid": float(sum(min(p.amount_paid, t) for p, t in totals)),
            "billsPaid": sum(1 for p, t in totals if p.amount_paid >= t - Decimal("0.01")),
            "billsNotPaid": sum(1 for p, t in totals if p.amount_paid < t - Decimal("0.01")),
            "lastDate": rows[0].bill_date.isoformat() if rows else "",
            "lastBillNo": rows[0].bill_no if rows else "",
        }
        summary["due"] = summary["total"] - summary["paid"]

        pay = params.get("pay", "")
        if pay in PAY_STATES:
            def state(p, t):
                if p.amount_paid >= t - Decimal("0.01"):
                    return "Paid"
                return "Part paid" if p.amount_paid > 0 else "Unpaid"
            totals = [(p, t) for p, t in totals if state(p, t) == pay]
        count = len(totals)
        try:
            limit = min(max(int(params.get("limit", 200)), 1), 500)
            offset = max(int(params.get("offset", 0)), 0)
        except ValueError:
            limit, offset = 200, 0
        page = [p for p, _ in totals[offset:offset + limit]]
        return Response({"purchases": [purchase_json(p) for p in page], "count": count, "summary": summary})

    def post(self, request):
        data = PurchaseCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        purchase = services.create_purchase(request.user, data.validated_data)
        show_buy = can_see_buy_price(request.user)
        return Response(
            {"purchase": purchase_json(purchase, show_buy),
             "batches": [batch_json(b, show_buy) for b in Batch.objects.filter(purchase=purchase)]},
            status=status.HTTP_201_CREATED)


class PurchasePaymentView(APIView):
    """Record a payment against one dealer bill. Owner only. Never more than the amount due."""

    permission_classes = [IsOwner]

    def post(self, request, pk):
        get_object_or_404(Purchase, pk=pk)
        data = PaymentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        purchase = Purchase.objects.get(pk=pk)
        purchase.record_payment(d["amount"], d["date"], d["mode"], d["reference"], request.user)
        purchase = Purchase.objects.select_related("dealer").prefetch_related("items", "payments").get(pk=pk)
        return Response({"purchase": purchase_json(purchase)}, status=status.HTTP_201_CREATED)


class DealerDuesView(APIView):
    """Owner: for every dealer, total bought, paid and still due."""

    permission_classes = [IsOwner]

    def get(self, request):
        return Response(reports.dealer_dues())


class PurchaseReceiveView(APIView):
    """Pending order -> received. The batch no. and expiry of every line are entered now."""

    permission_classes = [IsAppUser]

    def post(self, request, pk):
        get_object_or_404(Purchase, pk=pk)
        data = ReceiveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        purchase = services.receive_purchase(
            request.user, pk, data.validated_data["items"], bill_date=data.validated_data["date"])
        show_buy = can_see_buy_price(request.user)
        return Response({"purchase": purchase_json(purchase, show_buy),
                         "batches": [batch_json(b, show_buy) for b in Batch.objects.filter(purchase=purchase)]})
