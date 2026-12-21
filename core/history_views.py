"""Delete history: first a preview with the counts, then the deletion. Owner only."""
from datetime import date

from rest_framework.response import Response
from rest_framework.views import APIView

from . import history
from .api import rate_limit
from .demo import NotInDemo
from .permissions import IsOwner
from .serializers import HistorySerializer


def _read(request):
    data = HistorySerializer(data=request.data)
    data.is_valid(raise_exception=True)
    d = data.validated_data
    return d["what"], d["when"], d.get("from"), d.get("to"), d["confirm"]


class HistoryPreviewView(APIView):
    """How many bills, activity entries and dealer purchases a deletion would remove. Deletes nothing."""

    permission_classes = [IsOwner]

    def post(self, request):
        rate_limit(request, "history-preview")
        what, when, start, end, _ = _read(request)
        chosen = history.selection(what, when, start, end)
        n = history.counts(chosen)
        return Response({"label": chosen["label"], **n, "summary": history.describe(n), "keptNote": history.kept_note(n)})


class HistoryDeleteView(APIView):
    """Delete the chosen history for good. The request must say confirm=true (the screen asks first).
    Switched off in the demo."""

    permission_classes = [IsOwner, NotInDemo]

    def post(self, request):
        what, when, start, end, confirm = _read(request)
        if not confirm:
            return Response({"detail": "Please confirm the deletion."}, status=400)
        return Response(history.delete_history(request.user, what, when, start, end))
