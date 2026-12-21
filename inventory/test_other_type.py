"""The medicine Type "Other": it is always the last choice, and it asks for the user's own words ("Specify type", up to 30 characters)."""
import io
import re
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from openpyxl import Workbook
from rest_framework.test import APIClient

from accounts.models import User

from . import test_import
from .models import Dealer, Medicine

MESSAGE = "Specify the type (up to 30 characters)."


def make_user(username, role):
    return User.objects.create_user(username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
                                    phone="0000000001", role=role)


class OtherIsLastTests(SimpleTestCase):
    def test_other_is_the_last_choice_of_the_type_list_on_the_server_and_on_the_screens(self):
        self.assertEqual(Medicine.Type.values[-1], "Other")
        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        listed = re.search(r"const MED_TYPES=\[(.*?)\];", js).group(1)
        self.assertEqual(re.findall(r'"([^"]+)"', listed), Medicine.Type.values)  # the same list, in the same order, "Other" last
        self.assertEqual(js.count('"Tablet","Capsule"'), 1)  # the list is written once: every screen uses MED_TYPES


class OtherTypeApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.staff = make_user("owner", User.Role.OWNER), make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = APIClient(), APIClient()
        self.o.force_login(self.owner)
        self.s.force_login(self.staff)
        self.dealer = Dealer.objects.create(name="Sharma Agency")

    def body(self, **change):
        data = {"name": "Zinc Tonic", "company": "DemoCo", "system": "Homeopathic", "type": "Other", "typeOther": "Ointment", "price": "50", "low": 5,
                "dealerId": str(self.dealer.pk)}
        data.update(change)
        return data

    def test_other_without_words_is_refused(self):
        for words in ("", "   ", None):
            data = self.body(typeOther=words)
            response = self.o.post("/api/medicines/", data, format="json")
            self.assertEqual(response.status_code, 400, repr(words))
            self.assertEqual(response.data["detail"], MESSAGE, repr(words))
        missing = self.body()
        del missing["typeOther"]  # an older screen that does not send the words at all
        self.assertEqual(self.o.post("/api/medicines/", missing, format="json").data["detail"], MESSAGE)
        self.assertEqual(Medicine.objects.count(), 0)

    def test_other_with_words_is_saved_and_comes_back(self):
        response = self.o.post("/api/medicines/", self.body(typeOther="  Herbal   powder "), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        medicine = response.data["medicine"]
        self.assertEqual((medicine["type"], medicine["typeOther"]), ("Other", "Herbal powder"))  # spaces tidied
        saved = Medicine.objects.get()
        self.assertEqual((saved.type, saved.type_other), ("Other", "Herbal powder"))
        for url in ("/api/medicines/", "/api/stock/"):
            listed = next(m for m in self.s.get(url).data["medicines"] if m["name"] == "Zinc Tonic")
            self.assertEqual((listed["type"], listed["typeOther"]), ("Other", "Herbal powder"), url)

    def test_exactly_30_characters_are_fine_and_31_are_refused(self):
        self.assertEqual(self.o.post("/api/medicines/", self.body(typeOther="T" * 30), format="json").status_code, 201)
        response = self.o.post("/api/medicines/", self.body(name="Another", typeOther="T" * 31), format="json")
        self.assertEqual((response.status_code, response.data["detail"]), (400, MESSAGE))

    def test_other_types_the_receptionist_adds_follow_the_same_rule(self):
        self.assertEqual(self.s.post("/api/medicines/", self.body(typeOther=""), format="json").status_code, 400)
        self.assertEqual(self.s.post("/api/medicines/", self.body(), format="json").status_code, 201)

    def test_a_normal_type_keeps_no_words(self):
        response = self.o.post("/api/medicines/", self.body(type="Syrup", typeOther="left over text"), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((response.data["medicine"]["type"], response.data["medicine"]["typeOther"]), ("Syrup", ""))

    def test_editing_to_other_needs_words_and_editing_away_from_other_clears_them(self):
        pk = self.o.post("/api/medicines/", self.body(type="Tablet", typeOther=""), format="json").data["medicine"]["id"]
        refused = self.o.patch(f"/api/medicines/{pk}/", self.body(type="Other", typeOther=""), format="json")
        self.assertEqual((refused.status_code, refused.data["detail"]), (400, MESSAGE))
        self.assertEqual(Medicine.objects.get(pk=pk).type, "Tablet")
        self.assertEqual(self.o.patch(f"/api/medicines/{pk}/", self.body(type="Other", typeOther="Lotion"), format="json").status_code, 200)
        self.assertEqual(Medicine.objects.get(pk=pk).type_other, "Lotion")
        self.assertEqual(self.o.patch(f"/api/medicines/{pk}/", self.body(type="Gel", typeOther="Lotion"), format="json").status_code, 200)
        self.assertEqual((Medicine.objects.get(pk=pk).type, Medicine.objects.get(pk=pk).type_other), ("Gel", ""))
        self.assertEqual(self.s.patch(f"/api/medicines/{pk}/", self.body(), format="json").status_code, 403)  # still only the Owner edits

    def test_an_old_medicine_of_type_other_without_words_still_shows_and_can_be_listed(self):
        Medicine.objects.create(name="Old one", company="Old Co", price=10, type="Other")
        listed = next(m for m in self.s.get("/api/stock/").data["medicines"] if m["name"] == "Old one")
        self.assertEqual((listed["type"], listed["typeOther"]), ("Other", ""))  # the screen shows "Other"


class OtherTypeImportTests(test_import.ImportTestCase):
    def kept(self, name):
        medicine = Medicine.objects.get(name=name)
        return medicine.type, medicine.type_other

    def test_a_type_that_is_not_in_the_list_becomes_other_with_that_text_kept(self):
        rows = ("Zinc A,DemoCo,Ointment,50,5,,,,,", "Zinc B,DemoCo,Herbal Powder,50,5,,,,,", "Zinc C,DemoCo,syrup,50,5,,,,,", "Zinc D,DemoCo,,50,5,,,,,", "Zinc E,DemoCo,Other,50,5,,,,,")
        data = self.preview(self.csv(*rows)).data
        self.assertEqual((data["newMeds"], data["errs"]), (5, []))
        self.commit(self.csv(*rows))
        self.assertEqual(self.kept("Zinc A"), ("Other", "Ointment"))
        self.assertEqual(self.kept("Zinc B"), ("Other", "Herbal Powder"))
        self.assertEqual(self.kept("Zinc C"), ("Syrup", ""))   # a known type, any upper or lower case
        self.assertEqual(self.kept("Zinc D"), ("Tablet", ""))  # no type: the usual Tablet
        self.assertEqual(self.kept("Zinc E"), ("Other", ""))   # the word Other itself: nothing to keep

    def test_a_type_longer_than_30_characters_skips_the_row_with_its_number(self):
        long_type = "X" * 31
        data = self.preview(self.csv("Good,DemoCo,Gel,50,5,,,,,", f"Long,DemoCo,{long_type},50,5,,,,,")).data
        self.assertEqual([e["row"] for e in data["errs"]], [3])
        self.assertEqual(data["errs"][0]["msg"], "Long: type is too long (up to 30 characters).")
        self.assertEqual(data["importable"], 1)

    def test_an_excel_file_works_the_same_way(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["Medicine name", "Company", "Type", "Price", "Low limit"])
        sheet.append(["Zinc X", "DemoCo", "Powder", 50, 5])
        buffer = io.BytesIO()
        book.save(buffer)
        self.commit(SimpleUploadedFile("types.xlsx", buffer.getvalue()))
        self.assertEqual(self.kept("Zinc X"), ("Other", "Powder"))


class OtherTypeScreensTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        cls.css = Path(settings.BASE_DIR, "static/css/app.css").read_text(encoding="utf-8")

    def test_one_form_for_the_medicines_page_and_for_the_add_new_medicine_of_new_bill_and_stock_in(self):
        self.assertEqual(self.js.count('if(M.t==="med")'), 2)  # drawing the form, and saving it
        self.assertEqual(self.js.count('<select class="in" id="m-type">'), 1)
        self.assertIn('<select class="in" id="m-type">${MED_TYPES.map(t=>', self.js)

    def test_choosing_other_shows_a_specify_type_box_of_30_characters_that_is_hidden_otherwise(self):
        self.assertIn('<label class="f full" id="m-other-wrap" ${m.type==="Other"?"":"hidden"}><span>Specify type</span>', self.js)
        self.assertIn('<input class="in" id="m-typeother" maxlength="30"', self.js)
        self.assertIn('if(el.id==="m-type"){const w=document.getElementById("m-other-wrap");if(w){w.hidden=el.value!=="Other";', self.js)
        self.assertIn("[hidden]{display:none!important}", self.css)  # a hidden field really disappears, whatever display the field has

    def test_the_words_are_required_for_other_and_sent_to_the_server(self):
        self.assertIn('if(type==="Other"&&!typeOther)return mErr("Specify the type (up to 30 characters).");', self.js)
        self.assertIn('const body={name,company,system,dealerId:val("m-dealer"),type,typeOther:type==="Other"?typeOther:"",price,low};', self.js)

    def test_the_typed_words_are_what_the_screens_show_as_the_type(self):
        self.assertIn('const typeLabel=m=>m.type==="Other"&&m.typeOther?m.typeOther:m.type;', self.js)
        self.assertIn('<td class="ell" data-l="Type" title="${esc(typeLabel(m))}">${esc(typeLabel(m))}</td>', self.js)       # the Medicines table
        self.assertIn("<small>${esc(typeLabel(m))}${nb?`", self.js)                   # the picker of New Bill and Stock In
        self.assertIn("${esc(m.company)} · ${esc(typeLabel(m))} · Usable stock:", self.js)  # the batches window
        self.assertNotIn("${esc(m.type)}", self.js)  # no screen shows the bare type any more

    def test_the_medicines_filter_lists_the_types_in_the_form_order_so_other_is_last(self):
        self.assertIn("const types=MED_TYPES.filter(t=>S.medicines.some(m=>m.type===t));", self.js)
        self.assertNotIn("new Set(S.medicines.map(m=>m.type))", self.js)
