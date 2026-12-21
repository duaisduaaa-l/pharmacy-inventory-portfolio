"""Import medicines and stock from Excel / CSV. Everyone logged in (Owner and Receptionist) may use it."""
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import rate_limit
from core.permissions import IsAppUser

from . import importer


def _rows(request):
    upload = request.FILES.get("file")
    if upload is None:
        from django.core.exceptions import ValidationError

        raise ValidationError("Choose a file first.")
    return upload, importer.read_rows(upload)


class ImportPreviewView(APIView):
    """Read the file and say what would happen. Nothing is saved."""

    permission_classes = [IsAppUser]

    def post(self, request):
        rate_limit(request, "import")
        upload, rows = _rows(request)
        return Response(importer.summary_json(importer.analyse(rows, can_add_dealers=request.user.is_owner), upload.name))


class ImportCommitView(APIView):
    """Read the file again and save everything in one transaction."""

    permission_classes = [IsAppUser]

    def post(self, request):
        rate_limit(request, "import")
        upload, rows = _rows(request)
        return Response(importer.commit(request.user, rows, upload.name))
