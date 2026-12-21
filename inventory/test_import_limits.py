"""An .xlsx that unpacks to far more than any real spreadsheet is refused before it is opened."""
import io
import zipfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from openpyxl import Workbook
from rest_framework.test import APIClient

from accounts.models import User
from inventory import importer

SHEET_HEAD = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
              '<row r="1"><c r="A1" t="inlineStr"><is><t>')
SHEET_TAIL = "</t></is></c></row></sheetData></worksheet>"


def real_xlsx(rows):
    book = Workbook()
    sheet = book.active
    sheet.append(["Medicine name", "Company", "Price"])
    for i in range(rows):
        sheet.append([f"Medicine {i}", "Demo Co", 10 + i % 7])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def bomb_xlsx(megabytes):
    """A small file whose one sheet unpacks to `megabytes` MB of text (it compresses extremely well)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", SHEET_HEAD + "A" * (megabytes * 1_000_000) + SHEET_TAIL)
    return out.getvalue()


class ZipBombTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", password="Strong#123", name="Owner", email="owner@example.com",
                                              phone="9000000001", role=User.Role.OWNER)
        self.client_ = APIClient()
        self.client_.force_login(self.owner)

    def upload(self, data, path="/api/import/preview/"):
        return self.client_.post(path, {"file": SimpleUploadedFile("stock.xlsx", data)})

    def test_a_real_spreadsheet_with_thousands_of_rows_is_far_below_the_limit(self):
        data = real_xlsx(4000)
        archive = zipfile.ZipFile(io.BytesIO(data))
        unpacked = sum(part.file_size for part in archive.infolist())
        self.assertLess(unpacked, importer.MAX_UNPACKED_BYTES / 10, "a normal file must not come close to the limit")
        self.assertEqual(self.upload(data).status_code, 200)

    def test_a_small_file_that_unpacks_to_hundreds_of_megabytes_is_refused_without_being_opened(self):
        data = bomb_xlsx(120)
        self.assertLess(len(data), 500_000, "the bomb itself is tiny")
        with mock.patch("openpyxl.load_workbook") as opened:
            for path in ("/api/import/preview/", "/api/import/commit/"):
                answer = self.upload(data, path)
                self.assertEqual(answer.status_code, 400, path)
                self.assertIn("far bigger than it should be", answer.json()["detail"])
            opened.assert_not_called()

    def test_the_limit_is_a_setting_of_the_module(self):
        with mock.patch.object(importer, "MAX_UNPACKED_BYTES", 1_000):
            self.assertEqual(self.upload(real_xlsx(50)).status_code, 400)

    def test_a_zip_with_too_many_parts_is_refused(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            for i in range(importer.MAX_ZIP_MEMBERS + 1):
                archive.writestr(f"p{i}.xml", "x")
        self.assertEqual(self.upload(out.getvalue()).status_code, 400)

    def test_a_file_that_starts_like_a_zip_but_is_not_one_is_refused_politely(self):
        answer = self.upload(b"PK\x03\x04 this is not really a zip file")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("Could not read this Excel file", answer.json()["detail"])
