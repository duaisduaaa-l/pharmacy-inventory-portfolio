"""Bills API.

  everyone logged in : make a bill, see bills (a Receptionist only today's), ask to cancel a bill
  Owner only         : cancel a bill ("Yes, cancel bill" or directly) and reject a request ("No, keep bill")

There is no endpoint to edit or delete a bill, and none for "View Bill" / "Print Bill":
the draft preview is drawn in the browser only, so it can never save or change stock.
"""
from datetime import date

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import rate_limit
from core.permissions import IsAppUser, IsOwner, can_see_buy_price
from inventory.models import Batch
from inventory.serializers import batch_json

from . import services
from .models import Bill
from .serializers import BillCreateSerializer, ReasonSerializer, bill_json


def _fresh(bill_id):
    return services.bill_queryset().get(pk=bill_id)


def _bills_and_batches(bill_ids, user):
    """The bills plus the current state of every batch they touched (so the screen can update its stock).

    `bills` lists all of them; `bill` is the first one (the only one unless a cart had more than one system)."""
    bills = [_fresh(pk) for pk in bill_ids]
    batch_ids = {a.batch_id for bill in bills for item in bill.items.all() for a in item.allocations.all()}
    show_buy = can_see_buy_price(user)
    return {"bill": bill_json(bills[0]), "bills": [bill_json(b) for b in bills],
            "batches": [batch_json(b, show_buy) for b in Batch.objects.filter(pk__in=batch_ids)]}


def _bill_and_batches(bill_id, user):
    """One bill (cancel and keep answers)."""
    answer = _bills_and_batches([bill_id], user)
    return {"bill": answer["bill"], "batches": answer["batches"]}


def _parse_date(text):
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


class BillListCreateView(APIView):
    permission_classes = [IsAppUser]

    def get(self, request):
        """Bills, newest first (a Receptionist only gets today's).

        Optional filters: q (bill no., patient, phone), status (paid / cancel_req / cancelled), system (Homeopathic /
        Ayurvedic / Allopathic / Electrohomeopathic), when (today / 7), from, to, date (YYYY-MM-DD, store time zone). limit (default 200, most 500) and offset page through them.
        The answer also has `count`: how many bills match in all.
        """
        rate_limit(request, "bills-search")
        params = request.query_params
        bills = services.filter_bills(
            services.bills_visible_to(request.user), q=params.get("q", ""), status=params.get("status", ""),
            when=params.get("when", ""), start=_parse_date(params.get("from")), end=_parse_date(params.get("to")),
            day=_parse_date(params.get("date")), system=params.get("system", ""))
        count = bills.count()
        try:
            limit = min(max(int(params.get("limit", 200)), 1), 500)
            offset = max(int(params.get("offset", 0)), 0)
        except ValueError:
            limit, offset = 200, 0
        return Response({"bills": [bill_json(b) for b in bills[offset:offset + limit]], "count": count})

    def post(self, request):
        data = BillCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        bills = services.create_bills(request.user, data.validated_data)
        return Response(_bills_and_batches([b.pk for b in bills], request.user), status=status.HTTP_201_CREATED)


class BillSummaryView(APIView):
    """Owner: Bills History as Year -> Month -> Date with counts and totals. Same filters as the list
    (q, status, when). The bills of one date are loaded only when that date is opened (GET /api/bills/?date=...)."""

    permission_classes = [IsOwner]

    def get(self, request):
        rate_limit(request, "bills-search")
        params = request.query_params
        bills = services.filter_bills(Bill.objects.all(), q=params.get("q", ""), status=params.get("status", ""),
                                      when=params.get("when", ""), system=params.get("system", ""))
        return Response({"years": services.bills_summary(bills),
                         "requests": Bill.objects.filter(status=Bill.Status.CANCEL_REQUESTED).count()})


class BillDetailView(APIView):
    permission_classes = [IsAppUser]

    def get(self, request, pk):
        bill = get_object_or_404(services.bills_visible_to(request.user), pk=pk)
        return Response({"bill": bill_json(bill)})


class BillCancelRequestView(APIView):
    """Ask the Owner to cancel a bill (with a reason). A Receptionist can only ask for today's bills."""

    permission_classes = [IsAppUser]

    def post(self, request, pk):
        get_object_or_404(services.bills_visible_to(request.user), pk=pk)
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.request_cancel(request.user, pk, data.validated_data["reason"])
        return Response({"bill": bill_json(_fresh(pk))})


class BillCancelView(APIView):
    """Owner: "Yes, cancel bill" on a request, or cancel a paid bill directly with a reason."""

    permission_classes = [IsOwner]

    def post(self, request, pk):
        get_object_or_404(services.bill_queryset(), pk=pk)
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.cancel_bill(request.user, pk, data.validated_data["reason"])
        return Response(_bill_and_batches(pk, request.user))


class BillKeepView(APIView):
    """Owner: "No, keep bill"."""

    permission_classes = [IsOwner]

    def post(self, request, pk):
        get_object_or_404(services.bill_queryset(), pk=pk)
        services.keep_bill(request.user, pk)
        return Response({"bill": bill_json(_fresh(pk))})
