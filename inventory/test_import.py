"""Tests for importing medicines and stock from Excel / CSV."""
import io
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from openpyxl import Workbook
from rest_framework.test import APIClient

from accounts.models import User
from core.models import ActivityLog

from .importer import parse_expiry
from .models import Batch, Dealer, Medicine

HEADER = "Medicine name,Company,Type,Price,Low limit,Dealer,Batch no,Expiry,Qty,Buy price"


def make_user(username, role):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role)


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


def future(years=2, month=3):
    return f"{month:02d}/{timezone.localdate().year + years}"


class ParseExpiryTests(TestCase):
    def test_formats(self):
        cases = {"03/2028": date(2028, 3, 31), "3-2028": date(2028, 3, 31), "2028-03": date(2028, 3, 31),
                 "2028-03-15": date(2028, 3, 31), "Mar 2028": date(2028, 3, 31), "March-2028": date(2028, 3, 31),
                 "15-Mar-28": date(2028, 3, 31), "03-28": date(2028, 3, 31), "15/03/2028": date(2028, 3, 31),
                 "02/2028": date(2028, 2, 29), "12.2030": date(2030, 12, 31)}
        for text, expected in cases.items():
            self.assertEqual(parse_expiry(text), expected, text)

    def test_things_that_are_not_dates(self):
        for text in ("", "soon", "13/2028", "00/2028", "03/1990", "03/2500", "xyz 2028"):
            self.assertIsNone(parse_expiry(text), text)


class ImportTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = client_for(self.owner), client_for(self.staff)

    def csv(self, *rows, header=HEADER):
        return SimpleUploadedFile("stock.csv", ("\r\n".join([header, *rows]) + "\r\n").encode("utf-8"))

    # The helpers use the Owner unless told otherwise: only an Owner may add a dealer, and most of these tests
    # have dealers in their files. The Receptionist is passed in (client=self.s) where her rules are what is tested.
    def preview(self, upload, client=None):
        return (client or self.o).post("/api/import/preview/", {"file": upload}, format="multipart")

    def commit(self, upload, client=None):
        return (client or self.o).post("/api/import/commit/", {"file": upload}, format="multipart")

    def both(self, *rows, **kw):
        """(preview data, commit response) for the same CSV rows."""
        return self.preview(self.csv(*rows, **kw)).data, self.commit(self.csv(*rows, **kw))


class PreviewTests(ImportTestCase):
    def test_preview_counts_and_saves_nothing(self):
        exp = future()
        data = self.preview(self.csv(
            f"Arnica 30,DemoCo,Drops,95,10,Sharma Pharma,A1,{exp},24,62",
            f"Nux 30,DemoCo,Drops,70,8,,,,,",
            f"Belladonna 30,Example Labs,Drops,80,5,Gupta,B1,{exp},10,50")).data
        self.assertEqual((data["newMeds"], data["batches"], data["existing"], data["importable"]), (3, 2, 0, 3))
        self.assertEqual(data["newDealers"], ["Sharma Pharma", "Gupta"])
        self.assertEqual(data["errs"], [])
        self.assertEqual((Medicine.objects.count(), Batch.objects.count(), Dealer.objects.count(), ActivityLog.objects.count()), (0, 0, 0, 0))

    def test_only_name_company_and_price_are_needed(self):
        data = self.preview(self.csv("Arnica 30,DemoCo,,95,,,,,,")).data
        self.assertEqual((data["newMeds"], data["batches"], data["errs"]), (1, 0, []))

    def test_bad_rows_are_reported_with_the_row_number(self):
        exp = future()
        past = f"01/{timezone.localdate().year - 1}"
        data = self.preview(self.csv(
            f"Good 30,DemoCo,Drops,95,10,,G1,{exp},5,10",     # row 2: fine
            ",DemoCo,Drops,95,10,,,,,",                        # row 3
            "NoCompany,,Drops,95,10,,,,,",                   # row 4
            "NoPrice,DemoCo,Drops,,10,,,,,",                    # row 5
            "BadPrice,DemoCo,Drops,abc,10,,,,,",                # row 6
            "BadLow,DemoCo,Drops,5,xyz,,,,,",                   # row 7
            f"Half,DemoCo,Drops,5,1,,H1,,,",                    # row 8: batch without expiry and qty
            f"BadQty,DemoCo,Drops,5,1,,Q1,{exp},2.5,1",         # row 9
            f"ZeroQty,DemoCo,Drops,5,1,,Z1,{exp},0,1",          # row 10
            f"BadExp,DemoCo,Drops,5,1,,E1,someday,5,1",         # row 11
            f"Expired,DemoCo,Drops,5,1,,X1,{past},5,1",         # row 12
            f"BadBuy,DemoCo,Drops,5,1,,Y1,{exp},5,abc",         # row 13
        )).data
        reasons = {e["row"]: e["msg"] for e in data["errs"]}
        self.assertEqual(sorted(reasons), [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13])
        expected = {3: "Medicine name is empty.", 4: "NoCompany: company is empty.", 5: "NoPrice: price is missing or not a number.",
                    6: "BadPrice: price is missing or not a number.", 7: "BadLow: low limit is not a number.",
                    8: "Half: to add stock, fill Batch no, Expiry and Qty together.", 9: "BadQty: qty must be a whole number above 0.",
                    10: "ZeroQty: qty must be a whole number above 0.", 11: 'BadExp: expiry "someday" is not understood. Write it like 03/2028.',
                    12: "Expired: batch X1 has already expired.", 13: "BadBuy: buy price is not a number."}
        self.assertEqual(reasons, expected)
        self.assertEqual((data["newMeds"], data["batches"], data["importable"]), (1, 1, 1))  # only the good row

    def test_file_problems(self):
        for upload, message in (
            (SimpleUploadedFile("a.csv", b""), "no data rows"),
            (SimpleUploadedFile("a.csv", (HEADER + "\r\n").encode()), "no data rows"),
            (SimpleUploadedFile("a.csv", b"Company,Price\r\nDemoCo,5\r\n"), "No \"Medicine name\" column"),
        ):
            self.assertIn(message, self.preview(upload).data["errs"][0]["msg"])
        for upload, message in (
            (SimpleUploadedFile("a.txt", b"x"), "Excel (.xlsx) or CSV"), (SimpleUploadedFile("a.xls", b"x"), "Old .xls"),
            (SimpleUploadedFile("a.xlsx", b"not a zip"), "does not look like an Excel"),
            (SimpleUploadedFile("a.xlsx", b"PK\x03\x04broken"), "Could not read this Excel file"),
            (SimpleUploadedFile("a.csv", b"x" * 3_000_001), "too big"),
        ):
            response = self.preview(upload)
            self.assertEqual(response.status_code, 400, message)
            self.assertIn(message, response.data["detail"])
        self.assertEqual(self.s.post("/api/import/preview/", {}, format="multipart").status_code, 400)

    def test_headings_can_be_written_in_other_ways_and_in_any_order(self):
        upload = SimpleUploadedFile("a.csv", f"MRP,Item Name,Manufacturer,Qty,Batch,Exp,Cost\r\n95,Arnica 30,DemoCo,5,B1,{future()},60\r\n".encode())
        data = self.preview(upload).data
        self.assertEqual((data["newMeds"], data["batches"], data["errs"]), (1, 1, []))

    def test_semicolons_tabs_bom_and_old_excel_encoding(self):
        text = f"Medicine name;Company;Price\r\nArnica 30;DemoCo;95,5\r\n"
        self.assertEqual(self.preview(SimpleUploadedFile("a.csv", ("﻿" + text).encode("utf-8"))).data["newMeds"], 1)
        self.assertEqual(self.preview(SimpleUploadedFile("a.csv", "Medicine name\tCompany\tPrice\r\nArnica\tDemoCo\t95\r\n".encode())).data["newMeds"], 1)
        old = "Medicine name,Company,Price\r\nCalendula Créme,DemoCo,70\r\n".encode("cp1252")
        self.assertEqual(self.preview(SimpleUploadedFile("a.csv", old)).data["newMeds"], 1)

    def test_a_row_count_over_the_limit_is_refused(self):
        rows = [f"Med {i},DemoCo,Drops,5,1,,,,," for i in range(5001)]
        response = self.preview(self.csv(*rows))
        self.assertEqual(response.status_code, 400)
        self.assertIn("more than 5000 rows", response.data["detail"])


class CommitTests(ImportTestCase):
    def test_commit_creates_medicines_batches_and_dealers(self):
        exp = future(2, 3)
        response = self.commit(self.csv(f"Arnica 30,DemoCo,Drops,95.5,10,Sharma Pharma,A1,{exp},24,62.25", "Nux 30,DemoCo,Gel,70,8,,,,,"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["newMeds"], response.data["batches"], response.data["skipped"]), (2, 1, 0))
        arnica = Medicine.objects.get(name="Arnica 30")
        self.assertEqual((arnica.company, arnica.type, arnica.price, arnica.low_stock_limit, arnica.default_dealer.name),
                         ("DemoCo", "Drops", Decimal("95.50"), 10, "Sharma Pharma"))
        self.assertEqual(Medicine.objects.get(name="Nux 30").type, "Gel")
        batch = Batch.objects.get()
        self.assertEqual((batch.medicine, batch.batch_no, batch.qty_left, batch.buy_price, batch.dealer.name, batch.purchase),
                         (arnica, "A1", 24, Decimal("62.25"), "Sharma Pharma", None))
        self.assertEqual(batch.expiry, date(timezone.localdate().year + 2, 3, 31))  # month end
        self.assertEqual(Dealer.objects.count(), 1)

    def test_owner_and_receptionist_can_both_import(self):
        for i, client in enumerate((self.o, self.s)):
            self.assertEqual(self.commit(self.csv(f"Med {i},DemoCo,Drops,5,1,,,,,"), client).status_code, 200)
        self.assertEqual(Medicine.objects.count(), 2)

    def test_activity_log_records_who_imported(self):
        self.commit(self.csv("Arnica 30,DemoCo,Drops,95,10,,,,,", ",,,,,,,,,"), self.s)
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.action, entry.user_name, entry.detail), ("Imported from file", "Staff1", "stock.csv: 1 medicine added, 0 batches of stock added"))
        self.commit(self.csv(f"Nux,DemoCo,Drops,5,1,,N1,{future()},5,1", "Bad,,,,,,,,,"), self.o)
        last = ActivityLog.objects.order_by("-id").first()
        self.assertEqual((last.user_name, last.detail), ("Owner", "stock.csv: 1 medicine added, 1 batch of stock added, 1 row skipped"))

    def test_medicines_already_in_the_list_are_not_changed_only_stock_is_added(self):
        dealer = Dealer.objects.create(name="Old Dealer")
        arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"), low_stock_limit=3, type="Tablet", default_dealer=dealer)
        exp = future()
        data, response = self.both(f"arnica 30,democo,Drops,999,99,New Dealer,B1,{exp},10,5")
        self.assertEqual((data["newMeds"], data["existing"], data["batches"]), (0, 1, 1))
        self.assertEqual(response.status_code, 200)
        arnica.refresh_from_db()
        self.assertEqual((arnica.price, arnica.low_stock_limit, arnica.type, arnica.default_dealer), (Decimal("50"), 3, "Tablet", dealer))
        self.assertEqual(Medicine.objects.count(), 1)
        batch = Batch.objects.get()
        self.assertEqual((batch.medicine, batch.qty_left, batch.dealer.name), (arnica, 10, "New Dealer"))

    def test_stock_only_row_may_leave_company_empty_when_the_name_is_unique(self):
        arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        response = self.commit(self.csv(f"Arnica 30,,,,,,B9,{future()},4,1"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Batch.objects.get().medicine, arnica)

    def test_same_name_in_two_companies_needs_the_company_column(self):
        Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        Medicine.objects.create(name="Arnica 30", company="Sample Labs", price=Decimal("60"))
        data = self.preview(self.csv(f"Arnica 30,,,,,,B9,{future()},4,1")).data
        self.assertIn("more than one company", data["errs"][0]["msg"])
        ok = self.preview(self.csv(f"Arnica 30,Sample Labs,,,,,B9,{future()},4,1")).data
        self.assertEqual((ok["batches"], ok["errs"]), (1, []))
        new_company = self.preview(self.csv("Arnica 30,Example Labs,Drops,70,5,,,,,")).data
        self.assertEqual(new_company["newMeds"], 1)  # a third company is a new medicine

    def test_duplicate_and_expired_batches_are_refused(self):
        arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        Batch.objects.create(medicine=arnica, batch_no="B1", qty_left=1, buy_price=1, expiry=timezone.localdate() + timedelta(days=100))
        exp = future()
        data = self.preview(self.csv(
            f"Arnica 30,DemoCo,,,,,b1,{exp},5,1",              # row 2: batch already in stock (case does not matter)
            f"Nux 30,DemoCo,Drops,5,1,,N1,{exp},5,1",          # row 3: fine
            f"Nux 30,DemoCo,,,,,n1,{exp},5,1",                  # row 4: same batch twice in the file
            f"Nux 30,DemoCo,,,,,N2,{exp},5,1",                  # row 5: second batch of the new medicine: fine
        )).data
        self.assertEqual([(e["row"], e["msg"]) for e in data["errs"]],
                         [(2, "Arnica 30: batch b1 is already in stock."), (4, "Nux 30: batch n1 is already in stock.")])
        self.assertEqual((data["newMeds"], data["batches"]), (1, 2))

    def test_second_row_for_a_new_medicine_adds_another_batch_and_one_medicine(self):
        exp = future()
        response = self.commit(self.csv(f"Nux 30,DemoCo,Drops,5,1,,N1,{exp},5,1", f"Nux 30,DemoCo,,,,,N2,{exp},7,1"))
        self.assertEqual((response.data["newMeds"], response.data["batches"]), (1, 2))
        self.assertEqual(sorted(Batch.objects.values_list("batch_no", flat=True)), ["N1", "N2"])

    def test_row_for_a_medicine_already_listed_without_stock_is_skipped(self):
        Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        data = self.preview(self.csv("Arnica 30,DemoCo,Drops,95,10,,,,,")).data
        self.assertIn("already in the list and this row has no stock to add", data["errs"][0]["msg"])

    def test_unknown_dealers_are_created_and_known_ones_are_reused_ignoring_case(self):
        Dealer.objects.create(name="Sharma Pharma")
        self.commit(self.csv("A,DemoCo,Drops,5,1,sharma pharma,,,,", "B,DemoCo,Drops,5,1,Gupta,,,,", "C,DemoCo,Drops,5,1,GUPTA,,,,"))
        self.assertEqual(sorted(Dealer.objects.values_list("name", flat=True)), ["Gupta", "Sharma Pharma"])
        self.assertEqual(Medicine.objects.get(name="A").default_dealer.name, "Sharma Pharma")

    def test_commit_with_nothing_importable_is_refused(self):
        response = self.commit(self.csv("Bad,,,,,,,,,"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("nothing to import", response.data["detail"])
        self.assertEqual(ActivityLog.objects.count(), 0)

    def test_everything_is_saved_or_nothing_is(self):
        # A race: the batch appears between the preview and the save. The save must roll back completely.
        from unittest import mock

        from django.core.exceptions import ValidationError
        from django.db import IntegrityError

        from . import importer

        rows = importer.read_rows(self.csv(f"Nux 30,DemoCo,Drops,5,1,Gupta,N1,{future()},5,1", f"Belladonna,DemoCo,Drops,5,1,,B1,{future()},5,1"))
        real_create = Batch.objects.create
        calls = []

        def flaky(**kw):
            calls.append(kw["batch_no"])
            if len(calls) == 2:
                raise IntegrityError("duplicate")
            return real_create(**kw)

        with mock.patch.object(Batch.objects, "create", side_effect=flaky):
            with self.assertRaises(ValidationError):
                importer.commit(self.owner, rows, "stock.csv")
        self.assertEqual((Medicine.objects.count(), Batch.objects.count(), Dealer.objects.count(), ActivityLog.objects.count()), (0, 0, 0, 0))

    def test_a_deleted_medicine_is_treated_as_new(self):
        Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"), is_active=False)
        response = self.commit(self.csv("Arnica 30,DemoCo,Drops,95,10,,,,,"))
        self.assertEqual(response.data["newMeds"], 1)
        self.assertEqual(Medicine.objects.filter(is_active=True).count(), 1)

    def test_prices_with_currency_signs_and_commas(self):
        self.commit(SimpleUploadedFile("a.csv", 'Medicine name,Company,Price\r\nArnica,DemoCo,"₹1,250.50"\r\n'.encode("utf-8")))
        self.assertEqual(Medicine.objects.get().price, Decimal("1250.50"))


class ExcelTests(ImportTestCase):
    def workbook(self, rows, sheet2=None):
        book = Workbook()
        sheet = book.active
        for row in rows:
            sheet.append(row)
        if sheet2:
            book.create_sheet("Other").append(sheet2)
        buffer = io.BytesIO()
        book.save(buffer)
        return SimpleUploadedFile("stock.xlsx", buffer.getvalue())

    def test_xlsx_with_numbers_text_and_real_dates(self):
        expiry_date = datetime(timezone.localdate().year + 2, 3, 1)  # Excel turns "03/2028" typed in a cell into a date
        upload = self.workbook([
            ["Medicine name", "Company", "Type", "Price", "Low limit", "Dealer", "Batch no", "Expiry", "Qty", "Buy price"],
            ["Arnica 30", "DemoCo", "Drops", 95.5, 10, "Sharma", "A1", expiry_date, 24.0, 62.25],
            ["Nux 30", "DemoCo", "Drops", 70, 8, None, "N1", future(), 5, None],
            [None, None, None, None, None, None, None, None, None, None],
        ])
        data = self.preview(upload).data
        self.assertEqual((data["newMeds"], data["batches"], data["errs"]), (2, 2, []))
        upload.seek(0)
        self.assertEqual(self.commit(upload).status_code, 200)
        batch = Batch.objects.get(batch_no="A1")
        self.assertEqual((batch.qty_left, batch.buy_price, batch.expiry), (24, Decimal("62.25"), date(expiry_date.year, 3, 31)))
        self.assertEqual(Medicine.objects.get(name="Arnica 30").price, Decimal("95.50"))
        self.assertEqual(Batch.objects.get(batch_no="N1").buy_price, Decimal("0"))

    def test_only_the_first_sheet_is_read(self):
        upload = self.workbook([["Medicine name", "Company", "Price"], ["Arnica", "DemoCo", 5]],
                               sheet2=["Medicine name", "Company", "Price"])
        self.assertEqual(self.preview(upload).data["newMeds"], 1)


class ImportAccessTests(ImportTestCase):
    def test_not_logged_in(self):
        for url in ("/api/import/preview/", "/api/import/commit/"):
            self.assertEqual(APIClient().post(url, {"file": self.csv("A,DemoCo,Drops,5,1,,,,,")}, format="multipart").status_code, 401, url)

    def test_user_who_must_set_a_password_is_blocked(self):
        self.staff.must_change_password = True
        self.staff.save()
        response = client_for(self.staff).post("/api/import/preview/", {"file": self.csv("A,DemoCo,Drops,5,1,,,,,")}, format="multipart")
        self.assertEqual(response.status_code, 403)

class ReceptionistDealerTests(ImportTestCase):
    """Only the Owner may add a dealer, so a Receptionist's row with an unknown dealer is skipped."""

    ASK = "Ask the Owner to add this dealer first."

    def rows(self):
        exp = future()
        return (f"Arnica 30,DemoCo,Drops,95,10,Sharma Pharma,A1,{exp},24,62",   # a dealer that is already in the list
                f"Nux 30,DemoCo,Drops,70,8,Gupta Agency,N1,{exp},10,40",        # a dealer who is NOT in the list
                "Belladonna 30,DemoCo,Drops,80,5,,,,,",                          # no dealer at all
                f"Thuja 200,DemoCo,Drops,90,5,SHARMA PHARMA,T1,{exp},5,30")      # known dealer, other capitals

    def setUp(self):
        super().setUp()
        Dealer.objects.create(name="Sharma Pharma")

    def test_the_row_with_an_unknown_dealer_is_skipped_with_a_message_in_the_preview(self):
        data = self.preview(self.csv(*self.rows()), self.s).data
        self.assertEqual([e["row"] for e in data["errs"]], [3])
        self.assertIn("Nux 30", data["errs"][0]["msg"])
        self.assertIn("Gupta Agency", data["errs"][0]["msg"])
        self.assertTrue(data["errs"][0]["msg"].endswith(self.ASK), data["errs"][0]["msg"])
        self.assertEqual((data["newMeds"], data["batches"], data["importable"], data["newDealers"]), (3, 2, 3, []))

    def test_the_commit_saves_the_other_rows_and_creates_no_dealer(self):
        response = self.commit(self.csv(*self.rows()), self.s)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["newMeds"], response.data["batches"], response.data["skipped"], response.data["newDealers"]),
                         (3, 2, 1, []))
        self.assertEqual(sorted(Medicine.objects.values_list("name", flat=True)), ["Arnica 30", "Belladonna 30", "Thuja 200"])
        self.assertEqual(list(Dealer.objects.values_list("name", flat=True)), ["Sharma Pharma"])
        self.assertEqual(Batch.objects.filter(dealer__name="Sharma Pharma").count(), 2)  # both capital-letter spellings matched
        self.assertTrue(ActivityLog.objects.get().detail.endswith("1 row skipped"))

    def test_the_same_file_from_the_owner_creates_the_dealer(self):
        data = self.preview(self.csv(*self.rows()), self.o).data
        self.assertEqual((data["errs"], data["newDealers"], data["importable"]), ([], ["Gupta Agency"], 4))
        self.assertEqual(self.commit(self.csv(*self.rows()), self.o).data["skipped"], 0)
        self.assertEqual(sorted(Dealer.objects.values_list("name", flat=True)), ["Gupta Agency", "Sharma Pharma"])

    def test_once_the_owner_has_added_the_dealer_the_receptionist_can_import_the_row(self):
        row = f"Nux 30,DemoCo,Drops,70,8,Gupta Agency,N1,{future()},10,40"
        self.assertEqual(self.commit(self.csv(row), self.s).status_code, 400)  # nothing left to import
        self.o.post("/api/dealers/", {"name": "Gupta Agency"}, format="json")
        self.assertEqual(self.commit(self.csv(row), self.s).status_code, 200)
        self.assertEqual(Medicine.objects.get().default_dealer.name, "Gupta Agency")

    def test_a_dealer_name_with_extra_spaces_is_still_matched(self):
        data = self.preview(self.csv(f"Nux 30,DemoCo,Drops,70,8,  sharma   pharma ,N1,{future()},10,40"), self.s).data
        self.assertEqual((data["errs"], data["importable"]), ([], 1))

    def test_the_save_itself_also_refuses_to_create_a_dealer_for_a_receptionist(self):
        # A second lock: even if the analysis let such a row through, commit() must not create the dealer.
        from unittest import mock

        from django.core.exceptions import ValidationError

        from . import importer

        rows = importer.read_rows(self.csv(f"Nux 30,DemoCo,Drops,70,8,Gupta Agency,N1,{future()},10,40"))
        with mock.patch("inventory.importer.analyse", return_value=importer.analyse(rows)):
            with self.assertRaises(ValidationError) as caught:
                importer.commit(self.staff, rows, "stock.csv")
        self.assertIn(self.ASK, caught.exception.messages[0])
        self.assertEqual((Medicine.objects.count(), Dealer.objects.count(), ActivityLog.objects.count()), (0, 1, 0))
