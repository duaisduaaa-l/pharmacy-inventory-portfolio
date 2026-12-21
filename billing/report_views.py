"""Dashboard and Reports numbers. Owner only."""
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ParseError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import rate_limit
from core.models import System
from core.permissions import IsOwner

from . import reports
from .views import _parse_date


def chosen_store(request):
    """The store of ?system=Homeopathic|Ayurvedic|Allopathic|Electrohomeopathic. Empty: all stores. Anything else: a plain 400."""
    system = request.query_params.get("system", "")
    if system and system not in System.values:
        raise ParseError("Choose one of the four stores, or all stores.")
    return system or None


class OverviewView(APIView):
    """?system=<store> limits the numbers to one store; without it they are for all stores (with the numbers of each store)."""

    permission_classes = [IsOwner]

    def get(self, request):
        rate_limit(request, "reports")
        return Response(reports.overview(chosen_store(request)))


class SalesReportView(APIView):
    """?from=YYYY-MM-DD&to=YYYY-MM-DD. Without dates: this month so far. ?system=<store> limits it to one store."""

    permission_classes = [IsOwner]

    def get(self, request):
        rate_limit(request, "reports")
        today = timezone.localdate()
        start = _parse_date(request.query_params.get("from")) or today.replace(day=1)
        end = _parse_date(request.query_params.get("to")) or today
        if start > end:
            return Response({"detail": "From date must be before To date."}, status=400)
        if (end - start) > timedelta(days=3660):
            return Response({"detail": "Choose a shorter period (up to 10 years)."}, status=400)
        return Response(reports.sales_report(start, end, chosen_store(request)))
