"""Activity Log API. Owner only. Read only: nobody can edit the log (see core.models.ActivityLog)."""
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User

from .api import rate_limit
from .models import ActivityLog
from .permissions import IsOwner
from .utils import parse_date


def activity_json(entry):
    """One log line, in the shape the Activity Log screen uses."""
    role = User.Role(entry.role).label if entry.role in User.Role.values else ""
    return {
        "id": str(entry.pk), "ts": int(entry.time.timestamp() * 1000), "user": entry.user_name, "role": role,
        "type": entry.action, "kind": entry.kind, "detail": entry.detail, "warn": entry.warn,
    }


def filter_activity(params):
    """Search and filters: q (detail, user or action), user (exact name), action (exact),
    date (one day) or from / to. Dates are store days (Asia/Kolkata)."""
    entries = ActivityLog.objects.all()
    q = params.get("q", "").strip()
    if q:
        entries = entries.filter(Q(detail__icontains=q) | Q(user_name__icontains=q) | Q(action__icontains=q))
    if params.get("user"):
        entries = entries.filter(user_name=params["user"])
    if params.get("action"):
        entries = entries.filter(action=params["action"])
    if parse_date(params.get("date")):
        entries = entries.filter(time__date=parse_date(params["date"]))
    if parse_date(params.get("from")):
        entries = entries.filter(time__date__gte=parse_date(params["from"]))
    if parse_date(params.get("to")):
        entries = entries.filter(time__date__lte=parse_date(params["to"]))
    return entries


class ActivitySummaryView(APIView):
    """Year -> Month -> Date with how many actions happened (and how many were warnings), for the filters given.
    Also the lists for the "All users" and "All actions" drop-downs."""

    permission_classes = [IsOwner]

    def get(self, request):
        rate_limit(request, "activity")
        rows = (filter_activity(request.query_params).order_by().annotate(day=TruncDate("time")).values("day")
                .annotate(count=Count("id"), warns=Count("id", filter=Q(warn=True))).order_by("-day"))
        years = {}
        for row in rows:
            day = row["day"]
            year = years.setdefault(day.year, {"year": day.year, "count": 0, "months": {}})
            month = year["months"].setdefault(day.month, {"month": day.month, "count": 0, "days": []})
            month["days"].append({"date": day.isoformat(), "count": row["count"], "warns": row["warns"]})
            year["count"] += row["count"]
            month["count"] += row["count"]
        tree = [{**y, "months": [y["months"][m] for m in sorted(y["months"], reverse=True)]}
                for y in sorted(years.values(), key=lambda y: -y["year"])]
        return Response({
            "years": tree,
            "users": list(ActivityLog.objects.order_by("user_name").values_list("user_name", flat=True).distinct()),
            "types": list(ActivityLog.objects.order_by("action").values_list("action", flat=True).distinct()),
        })


class ActivityListView(APIView):
    """Log lines, newest first. Filters as above. limit (default 200, most 1000) and offset page through them;
    `count` is how many match in all."""

    permission_classes = [IsOwner]

    def get(self, request):
        rate_limit(request, "activity")
        params = request.query_params
        entries = filter_activity(params)
        try:
            limit = min(max(int(params.get("limit", 200)), 1), 1000)
            offset = max(int(params.get("offset", 0)), 0)
        except ValueError:
            limit, offset = 200, 0
        return Response({"entries": [activity_json(e) for e in entries[offset:offset + limit]], "count": entries.count()})
