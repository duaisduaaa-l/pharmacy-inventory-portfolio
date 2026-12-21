"""The system of a medicine (Homeopathic / Ayurvedic / Allopathic / Electrohomeopathic): the migration, the add and edit rules,
and the import column."""
import csv
import io
import re
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from openpyxl import Workbook
from rest_framework.test import APIClient

from accounts.models import User
from core.models import ActivityLog

from . import test_import
from .models import Batch, Dealer, Medicine

HOMEO, AYUR, ALLO, ELECTRO = "Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"
SYSTEM_MESSAGE = "Choose the system: Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic."
# The columns of the Excel template the staff use, in this order.
STAFF_HEADER = "Medicine name,Company,System,Type,Price,Low stock limit,Dealer,Batch no,Expiry,Qty,Buy price"


def latest():
    return MigrationExecutor(connection).loader.graph.leaf_nodes()


class MigrationTests(TransactionTestCase):
    """Old data (made before systems and separate stores existed) must come out right: Homeopathic medicines, bills that print as
    before with the same numbers, and a Homeopathic counter that carries on where it was."""

    BEFORE = [("inventory", "0001_initial"), ("billing", "0002_alter_billitem_options_alter_billitembatch_options"), ("core", "0001_initial")]

    def tearDown(self):
        MigrationExecutor(connection).migrate(latest())  # the other tests need the final tables
        super().tearDown()

    def old_world(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        return executor.loader.project_state(self.BEFORE).apps

    def new_world(self):
        executor = MigrationExecutor(connection)
        executor.migrate(latest())
        return executor.loader.project_state(latest()).apps

    def test_every_existing_medicine_becomes_homeopathic_and_old_bills_keep_their_numbers_and_their_printed_details(self):
        old = self.old_world()
        self.assertNotIn("system", [f.name for f in old.get_model("inventory", "Medicine")._meta.get_fields()])
        old.get_model("core", "StoreSettings").objects.create(pk=1, store_name="Old Store Name", phone="0000000001", address="Old Road")
        for n in range(3):
            old.get_model("inventory", "Medicine").objects.create(name=f"Old medicine {n}", company="Old Co", price=Decimal("10"), low_stock_limit=5)
        for number in (1001, 1002, 1003):
            old.get_model("billing", "Bill").objects.create(number=number, patient_name="Old Patient", total=Decimal("10"), created_by_name="Old Staff")

        new = self.new_world()
        self.assertEqual(list(new.get_model("inventory", "Medicine").objects.values_list("system", flat=True)), [HOMEO] * 3)
        bills = list(new.get_model("billing", "Bill").objects.order_by("number"))
        self.assertEqual([b.number for b in bills], [1001, 1002, 1003])  # numbers exactly as they were
        for bill in bills:  # all in the Homeopathic store's series, printing exactly as before
            self.assertEqual((bill.system, bill.store_name, bill.store_phone, bill.store_address, bill.store_licence, bill.store_gstin, bill.store_footer),
                             (HOMEO, "Old Store Name", "0000000001", "Old Road", "", "", ""))
        store = new.get_model("core", "StoreSettings").objects.get(pk=1)
        self.assertEqual((store.store_name, store.licence_no, store.gstin, store.footer), ("Old Store Name", "", "", ""))
        # the other stores start with a placeholder name and nothing else: nothing is borrowed from the main store
        self.assertEqual(list(new.get_model("core", "StoreProfile").objects.order_by("id").values_list(
            "system", "name", "phone", "address", "licence_no", "gstin", "footer")),
            [(AYUR, "My Ayurvedic Store", "", "", "", "", ""), (ALLO, "My Pharmacy", "", "", "", "", ""),
             (ELECTRO, "My Electrohomeopathic Store", "", "", "", "", "")])

    def test_the_homeopathic_counter_carries_on_after_the_highest_number_and_the_other_three_start_at_1001(self):
        old = self.old_world()
        old.get_model("billing", "BillNumberCounter").objects.create(pk=1, last_number=1050)  # bills 1004 to 1050 were deleted long ago
        for number in (1001, 1002, 1003):
            old.get_model("billing", "Bill").objects.create(number=number, patient_name="Old Patient", total=Decimal("10"), created_by_name="Old Staff")
        new = self.new_world()
        counters = dict(new.get_model("billing", "BillNumberCounter").objects.values_list("system", "last_number"))
        self.assertEqual(counters, {HOMEO: 1050, AYUR: 1000, ALLO: 1000, ELECTRO: 1000})  # the next numbers: 1051, 1001, 1001, 1001
        from billing.models import BillNumberCounter  # the real model works on the migrated tables too
        self.assertEqual([BillNumberCounter.next_number(s) for s in (HOMEO, AYUR, ALLO, ELECTRO)], [1051, 1001, 1001, 1001])

    def test_a_counter_that_is_behind_the_bills_is_pulled_up_so_no_number_is_given_twice(self):
        old = self.old_world()
        old.get_model("billing", "BillNumberCounter").objects.create(pk=1, last_number=1001)
        for number in (1001, 1002, 1003):
            old.get_model("billing", "Bill").objects.create(number=number, patient_name="Old Patient", total=Decimal("10"), created_by_name="Old Staff")
        new = self.new_world()
        self.assertEqual(new.get_model("billing", "BillNumberCounter").objects.get(system=HOMEO).last_number, 1003)

    def test_a_brand_new_database_gets_four_counters_at_1000_and_no_bill_needs_a_store_settings_row(self):
        old = self.old_world()
        old.get_model("billing", "Bill").objects.create(number=1001, patient_name="Old Patient", total=Decimal("10"), created_by_name="Old Staff")
        new = self.new_world()  # (there was no StoreSettings row at all)
        bill = new.get_model("billing", "Bill").objects.get(number=1001)
        self.assertEqual((bill.system, bill.store_name), (HOMEO, ""))
        self.assertEqual(dict(new.get_model("billing", "BillNumberCounter").objects.values_list("system", "last_number")),
                         {HOMEO: 1001, AYUR: 1000, ALLO: 1000, ELECTRO: 1000})


def make_user(username, role):
    return User.objects.create_user(username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
                                    phone="0000000001", role=role)


class MedicineApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.staff = make_user("owner", User.Role.OWNER), make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = APIClient(), APIClient()
        self.o.force_login(self.owner)
        self.s.force_login(self.staff)
        self.dealer = Dealer.objects.create(name="Sharma Agency")

    def body(self, **change):
        data = {"name": "Arnica 30", "company": "DemoCo", "system": HOMEO, "type": "Drops", "price": "50", "low": 5, "dealerId": str(self.dealer.pk)}
        data.update(change)
        return data

    def test_a_medicine_cannot_be_saved_without_a_valid_system(self):
        for system in (None, "", "  ", "Unani", "homeopathic", "ALLOPATHIC", "electrohomeopathic", 5, ["Homeopathic"]):
            data = self.body(system=system)
            response = self.o.post("/api/medicines/", data, format="json")
            self.assertEqual(response.status_code, 400, system)
            self.assertEqual(response.data["detail"], SYSTEM_MESSAGE, system)
        missing = self.body()
        del missing["system"]
        response = self.s.post("/api/medicines/", missing, format="json")  # a Receptionist is checked the same way
        self.assertEqual((response.status_code, response.data["detail"]), (400, SYSTEM_MESSAGE))
        self.assertEqual(Medicine.objects.count(), 0)

    def test_each_of_the_four_systems_is_saved_and_returned_everywhere_the_medicine_list_is_sent(self):
        systems = (HOMEO, AYUR, ALLO, ELECTRO)
        for number, system in enumerate(systems):
            response = self.o.post("/api/medicines/", self.body(name=f"Medicine {number}", system=system), format="json")
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data["medicine"]["system"], system)
            self.assertEqual(Medicine.objects.get(name=f"Medicine {number}").system, system)
        for url, key in (("/api/medicines/", "medicines"), ("/api/stock/", "medicines")):
            listed = {m["name"]: m["system"] for m in self.s.get(url).data[key]}
            self.assertEqual(listed, {f"Medicine {n}": s for n, s in enumerate(systems)}, url)

    def test_a_receptionist_can_add_a_medicine_but_only_the_owner_can_edit_or_delete(self):
        added = self.s.post("/api/medicines/", self.body(system=ELECTRO), format="json")
        self.assertEqual(added.status_code, 201, added.data)
        pk = added.data["medicine"]["id"]
        self.assertEqual(self.s.patch(f"/api/medicines/{pk}/", self.body(system=AYUR), format="json").status_code, 403)
        self.assertEqual(self.s.delete(f"/api/medicines/{pk}/").status_code, 403)
        self.assertEqual(Medicine.objects.get(pk=pk).system, ELECTRO)

    def test_the_owner_can_change_the_system_and_the_log_says_so(self):
        pk = self.o.post("/api/medicines/", self.body(), format="json").data["medicine"]["id"]
        response = self.o.patch(f"/api/medicines/{pk}/", self.body(system=ELECTRO), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Medicine.objects.get(pk=pk).system, ELECTRO)
        self.assertIn("(system Homeopathic → Electrohomeopathic)", ActivityLog.objects.filter(action=ActivityLog.Action.MEDICINE_EDITED).latest("id").detail)
        self.assertEqual(self.o.patch(f"/api/medicines/{pk}/", self.body(system=""), format="json").status_code, 400)  # editing needs it too

    def test_the_same_name_by_two_companies_are_two_medicines_and_both_arrive_with_their_company(self):
        self.o.post("/api/medicines/", self.body(company="DemoCo"), format="json")
        self.assertEqual(self.o.post("/api/medicines/", self.body(company="Sample Labs"), format="json").status_code, 201)
        companies = sorted(m["company"] for m in self.s.get("/api/stock/").data["medicines"] if m["name"] == "Arnica 30")
        self.assertEqual(companies, ["DemoCo", "Sample Labs"])  # the picker shows "Arnica 30, DemoCo" and "Arnica 30, Sample Labs"

    def test_name_and_company_stay_unique_whatever_the_system(self):
        self.o.post("/api/medicines/", self.body(system=HOMEO), format="json")
        response = self.o.post("/api/medicines/", self.body(system=ALLO), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("already in the list", response.data["detail"])


class ImportSystemColumnTests(test_import.ImportTestCase):
    def future(self):
        return test_import.future()

    def staff_csv(self, *rows):
        return self.csv(*rows, header=STAFF_HEADER)

    def system_of(self, name):
        return Medicine.objects.get(name=name).system

    def test_the_staff_template_in_its_own_column_order_imports_with_each_system(self):
        exp = self.future()
        rows = (f"Arnica 30,DemoCo,Homeopathic,Drops,95,10,Sharma Pharma,A1,{exp},24,62",
                f"Ashwagandha,Herbal Co,Ayurvedic,Tablet,180,10,Sharma Pharma,B1,{exp},12,120",
                f"Paracetamol,Pharma Co,Allopathic,Tablet,30,30,Sharma Pharma,C1,{exp},50,18",
                f"Red Spagyric,Electro Co,Electrohomeopathic,Drops,150,6,Sharma Pharma,D1,{exp},10,95")
        data = self.preview(self.staff_csv(*rows)).data
        self.assertEqual((data["newMeds"], data["batches"], data["errs"], data["importable"]), (4, 4, [], 4))
        self.assertEqual(self.commit(self.staff_csv(*rows)).status_code, 200)
        self.assertEqual([self.system_of(n) for n in ("Arnica 30", "Ashwagandha", "Paracetamol", "Red Spagyric")], [HOMEO, AYUR, ALLO, ELECTRO])
        self.assertEqual(Medicine.objects.get(name="Paracetamol").type, "Tablet")
        self.assertEqual(Batch.objects.count(), 4)
        self.assertEqual(Medicine.objects.get(name="Ashwagandha").low_stock_limit, 10)  # "Low stock limit" is understood

    def test_the_value_may_be_written_in_any_upper_or_lower_case(self):
        self.commit(self.staff_csv("A One,Co,AYURVEDIC,Tablet,5,1,,,,", "A Two,Co,allopathic,Tablet,5,1,,,,", "A Three,Co,  HomeoPathic ,Tablet,5,1,,,,",
                                   "A Four,Co,ELECTROHOMEOPATHIC,Drops,5,1,,,,"))
        self.assertEqual([self.system_of(n) for n in ("A One", "A Two", "A Three", "A Four")], [AYUR, ALLO, HOMEO, ELECTRO])

    def test_electrohomeopathic_may_also_be_written_with_spaces_or_a_dash(self):
        self.commit(self.staff_csv("E One,Co,Electro Homeopathic,Drops,5,1,,,,", "E Two,Co,electro-homeopathic,Drops,5,1,,,,", "E Three,Co,Electro-Homoeopathic,Drops,5,1,,,,"))
        self.assertEqual(self.system_of("E One"), ELECTRO)
        self.assertEqual(self.system_of("E Two"), ELECTRO)
        self.assertFalse(Medicine.objects.filter(name="E Three").exists())  # "Homoeopathic" is another spelling: the row is refused, not guessed

    def test_the_heading_may_also_be_called_category(self):
        header = "Medicine name,Company,Category,Type,Price,Low stock limit,Dealer,Batch no,Expiry,Qty,Buy price"
        self.commit(self.csv("A One,Co,Ayurvedic,Tablet,5,1,,,,", header=header))
        self.assertEqual(self.system_of("A One"), AYUR)

    def test_an_empty_system_means_homeopathic(self):
        self.commit(self.staff_csv("A One,Co,,Tablet,5,1,,,,"))
        self.assertEqual(self.system_of("A One"), HOMEO)

    def test_a_file_without_a_system_column_still_works_and_everything_is_homeopathic(self):
        data = self.preview(self.csv("A One,Co,Tablet,5,1,,,,,", "A Two,Co,Tablet,5,1,,,,,")).data  # the old header
        self.assertEqual((data["newMeds"], data["errs"]), (2, []))
        self.commit(self.csv("A One,Co,Tablet,5,1,,,,,", "A Two,Co,Tablet,5,1,,,,,"))
        self.assertEqual(set(Medicine.objects.values_list("system", flat=True)), {HOMEO})

    def test_any_other_word_skips_that_row_with_its_row_number_and_the_good_rows_still_import(self):
        rows = ("Good One,Co,Ayurvedic,Tablet,5,1,,,,",   # row 2
                "Bad One,Co,Unani,Tablet,5,1,,,,",        # row 3
                "Good Two,Co,Allopathic,Tablet,5,1,,,,",  # row 4
                "Bad Two,Co,Herbal,Tablet,5,1,,,,")       # row 5
        data = self.preview(self.staff_csv(*rows)).data
        self.assertEqual([e["row"] for e in data["errs"]], [3, 5])
        self.assertEqual(data["errs"][0]["msg"], 'Bad One: System "Unani" is not understood. Use Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic.')
        self.assertEqual((data["newMeds"], data["importable"]), (2, 2))
        self.commit(self.staff_csv(*rows))
        self.assertEqual(sorted(Medicine.objects.values_list("name", flat=True)), ["Good One", "Good Two"])
        self.assertEqual(ActivityLog.objects.filter(action=ActivityLog.Action.IMPORTED).latest("id").detail.count("2 rows skipped"), 1)

    def test_a_system_on_a_stock_only_row_of_an_existing_medicine_must_match_or_the_row_is_skipped(self):
        Medicine.objects.create(name="Ashwagandha", company="Herbal Co", system=AYUR, price=Decimal("100"))
        exp = self.future()
        data = self.preview(self.staff_csv(
            f"Ashwagandha,Herbal Co,Ayurvedic,Tablet,100,5,,B1,{exp},10,50",     # row 2: same system, fine
            f"Ashwagandha,Herbal Co,,Tablet,100,5,,B2,{exp},10,50",              # row 3: empty, fine (the list decides)
            f"Ashwagandha,Herbal Co,Allopathic,Tablet,100,5,,B3,{exp},10,50")).data  # row 4: stock must not go under another system
        self.assertEqual([e["row"] for e in data["errs"]], [4])
        self.assertIn("already in the list as Ayurvedic, but this row says Allopathic", data["errs"][0]["msg"])
        self.commit(self.staff_csv(f"Ashwagandha,Herbal Co,Ayurvedic,Tablet,100,5,,B1,{exp},10,50", f"Ashwagandha,Herbal Co,,Tablet,100,5,,B2,{exp},10,50"))
        self.assertEqual(Batch.objects.filter(medicine__name="Ashwagandha").count(), 2)
        self.assertEqual(self.system_of("Ashwagandha"), AYUR)  # an import never changes a medicine that is already in the list

    def test_two_rows_of_one_new_medicine_must_agree_on_the_system(self):
        exp = self.future()
        data = self.preview(self.staff_csv(f"New One,Co,Ayurvedic,Tablet,5,1,,N1,{exp},5,1", f"New One,Co,Allopathic,Tablet,5,1,,N2,{exp},5,1",
                                           f"New One,Co,,Tablet,5,1,,N3,{exp},5,1")).data
        self.assertEqual([e["row"] for e in data["errs"]], [3])  # row 4 has no system: it follows the first row
        self.assertIn("an earlier row in this file makes it Ayurvedic", data["errs"][0]["msg"])

    def test_a_receptionist_can_import_with_the_system_column_too(self):
        response = self.commit(self.staff_csv("Staff One,Co,Electrohomeopathic,Tablet,5,1,,,,"), client=self.s)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.system_of("Staff One"), ELECTRO)

    def test_an_excel_file_works_the_same_way(self):
        book = Workbook()
        sheet = book.active
        sheet.append(STAFF_HEADER.split(","))
        sheet.append(["X Ayur", "Herbal Co", "Ayurvedic", "Tablet", 80, 4, None, None, None, None, None])
        sheet.append(["X Electro", "Electro Co", "Electrohomeopathic", "Drops", 80, 4, None, None, None, None, None])
        sheet.append(["X Bad", "Herbal Co", "Siddha", "Tablet", 80, 4, None, None, None, None, None])
        buffer = io.BytesIO()
        book.save(buffer)
        upload = SimpleUploadedFile("stock.xlsx", buffer.getvalue())
        data = self.preview(upload).data
        self.assertEqual((data["newMeds"], [e["row"] for e in data["errs"]]), (2, [4]))

    def test_the_sample_file_of_the_screen_imports_cleanly_and_has_the_staff_column_order(self):
        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        text = re.search(r"const csv=`([^`]*)`;", js).group(1).replace("\\r\\n", "\r\n")
        # the screen writes the expiry years from today's date (${y+3} and so on), so the sample never goes out of date
        text = re.sub(r"\$\{y\+(\d)\}", lambda found: str(timezone.localdate().year + int(found.group(1))), text)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(",".join(rows[0]), STAFF_HEADER)
        self.assertEqual({r[2] for r in rows[1:]}, {HOMEO, AYUR, ALLO, ELECTRO})  # the sample shows all four
        upload = SimpleUploadedFile("sample.csv", text.encode("utf-8"))
        data = self.preview(upload).data
        self.assertEqual((data["errs"], data["newMeds"], data["importable"]), ([], len(rows) - 1, len(rows) - 1))
