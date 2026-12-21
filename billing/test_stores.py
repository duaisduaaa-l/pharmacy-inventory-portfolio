"""The four stores: their own bill number series, and their own details (name, phone, address, licence number) on their bills."""
import threading
from decimal import Decimal

from django.db import IntegrityError, connections, transaction
from django.test import TransactionTestCase

from accounts.models import User
from core.models import SYSTEM_ORDER, ActivityLog, StoreProfile, StoreSettings, bill_ref, store_label
from inventory.models import Batch, Medicine

from . import services
from .models import Bill, BillNumberCounter
from .test_systems import ALLO, AYUR, ELECTRO, HOMEO, SystemsTestCase


class NumberingTests(SystemsTestCase):
    def test_every_store_has_its_own_series_and_the_same_number_can_exist_in_two_stores(self):
        self.save(items=self.lines((self.arnica, 1)))
        self.save(items=self.lines((self.arnica, 1)))
        self.save(items=self.lines((self.paracetamol, 1)))
        self.save(items=self.lines((self.spagyric, 1)))
        self.assertEqual(sorted(Bill.objects.values_list("system", "number")), [(ALLO, 1001), (ELECTRO, 1001), (HOMEO, 1001), (HOMEO, 1002)])
        self.assertEqual({c.system: c.last_number for c in BillNumberCounter.objects.all() if c.last_number > 1000},
                         {HOMEO: 1002, ALLO: 1001, ELECTRO: 1001})

    def test_a_number_is_unique_only_inside_its_store(self):
        Bill.objects.create(number=1001, system=HOMEO, patient_name="A", total=1, created_by_name="Y")
        Bill.objects.create(number=1001, system=ALLO, patient_name="B", total=1, created_by_name="Y")  # fine: another store
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bill.objects.create(number=1001, system=HOMEO, patient_name="C", total=1, created_by_name="Y")  # the same store: refused

    def test_the_counters_do_not_touch_each_other(self):
        self.assertEqual([BillNumberCounter.next_number(ALLO) for _ in range(3)], [1001, 1002, 1003])
        self.assertEqual(BillNumberCounter.next_number(AYUR), 1001)
        self.assertEqual(BillNumberCounter.next_number(), 1001)  # with no store named it is the Homeopathic one

    def test_a_bill_is_named_with_its_store_everywhere_it_is_shown(self):
        self.assertEqual([store_label(s) for s in SYSTEM_ORDER], ["Homeopathic", "Ayurvedic", "Pharmacy", "Electrohomeopathic"])
        self.assertEqual(bill_ref(ALLO, 1001), "Pharmacy #1001")
        self.assertEqual(bill_ref(HOMEO, 1004), "Homeopathic #1004")
        bill = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.assertEqual(Bill.objects.get(pk=bill["id"]).ref, "Pharmacy #1001")
        self.assertEqual(str(Bill.objects.get(pk=bill["id"])), "Pharmacy #1001 for Ravi Kumar")

    def test_the_bill_list_is_newest_first_across_the_stores(self):
        for medicine in (self.arnica, self.paracetamol, self.arnica, self.spagyric):
            self.save(items=self.lines((medicine, 1)))
        order = [(b["system"], b["no"]) for b in self.o.get("/api/bills/").data["bills"]]
        self.assertEqual(order, [(ELECTRO, 1001), (HOMEO, 1002), (ALLO, 1001), (HOMEO, 1001)])


class SearchByStoreAndNumberTests(SystemsTestCase):
    def setUp(self):
        super().setUp()
        self.save(items=self.lines((self.arnica, 1)))                     # Homeopathic #1001
        self.save(items=self.lines((self.arnica, 1)))                     # Homeopathic #1002
        self.save(items=self.lines((self.paracetamol, 1)))                # Pharmacy #1001
        self.save(items=self.lines((self.paracetamol, 1)))                # Pharmacy #1002

    def found(self, q):
        return self.refs(self.o.get("/api/bills/", {"q": q}))

    def test_a_bill_is_found_by_the_name_it_is_shown_with(self):
        self.assertEqual(self.found("Pharmacy #1001"), [(ALLO, 1001)])
        self.assertEqual(self.found("pharmacy 1002"), [(ALLO, 1002)])
        self.assertEqual(self.found("Homeopathic#1002"), [(HOMEO, 1002)])
        self.assertEqual(self.found("Allopathic #1001"), [(ALLO, 1001)])  # the system's own name works too

    def test_the_store_alone_lists_all_its_bills(self):
        self.assertEqual(self.found("Pharmacy"), [(ALLO, 1001), (ALLO, 1002)])

    def test_a_number_alone_finds_it_in_every_store(self):
        self.assertEqual(self.found("1001"), [(ALLO, 1001), (HOMEO, 1001)])
        self.assertEqual(self.found("#1002"), [(ALLO, 1002), (HOMEO, 1002)])

    def test_ordinary_searches_still_work(self):
        self.assertEqual(len(self.found("Ravi")), 4)
        self.assertEqual(self.found("nobody"), [])


class StoreDetailsApiTests(SystemsTestCase):
    def test_the_four_stores_come_with_placeholder_names_until_the_owner_types_the_real_ones(self):
        stores = self.s.get("/api/store/").data["stores"]  # a Receptionist needs them to draw the bill preview
        self.assertEqual([(s["system"], s["label"], s["name"]) for s in stores],
                         [(HOMEO, "Homeopathic", "My Homeopathic Store"), (AYUR, "Ayurvedic", "My Ayurvedic Store"),
                          (ALLO, "Pharmacy", "My Pharmacy"), (ELECTRO, "Electrohomeopathic", "My Electrohomeopathic Store")])

    def test_the_owner_sets_name_phone_address_and_licence_number_of_every_store(self):
        body = {"clinic": {"name": "Sample Homeo Shop", "doctor": "Sample Owner", "phone": "0000000001", "address": "Main Road", "licence": " HOM-LIC-1 "},
                "stores": [{"system": AYUR, "name": " Sample   Herbal House ", "phone": "0000000002", "address": "Herb Lane", "licence": "AYU-LIC-2"},
                           {"system": ALLO, "name": "Sample Chemist", "licence": "DRUG-LIC-3, 20B-4"},
                           {"system": ELECTRO, "name": "Sample Electro Shop"}]}
        self.assertEqual(self.s.patch("/api/store/", body, format="json").status_code, 403)
        self.assertEqual(StoreSettings.load().licence_no, "")
        response = self.o.patch("/api/store/", body, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        by = {s["system"]: s for s in response.data["stores"]}
        self.assertEqual((by[HOMEO]["name"], by[HOMEO]["licence"], by[HOMEO]["phone"], by[HOMEO]["address"]),
                         ("Sample Homeo Shop", "HOM-LIC-1", "0000000001", "Main Road"))
        self.assertEqual((by[AYUR]["name"], by[AYUR]["licence"], by[AYUR]["phone"], by[AYUR]["address"]),
                         ("Sample Herbal House", "AYU-LIC-2", "0000000002", "Herb Lane"))
        self.assertEqual((by[ALLO]["name"], by[ALLO]["licence"]), ("Sample Chemist", "DRUG-LIC-3, 20B-4"))
        self.assertEqual(by[ELECTRO]["name"], "Sample Electro Shop")
        self.assertEqual(response.data["clinic"]["licence"], "HOM-LIC-1")
        self.assertEqual(StoreSettings.load().licence_no, "HOM-LIC-1")
        self.assertEqual(StoreProfile.objects.get(system=AYUR).licence_no, "AYU-LIC-2")
        self.assertTrue(ActivityLog.objects.filter(action=ActivityLog.Action.STORE_UPDATED).exists())

    def test_nothing_is_borrowed_from_the_main_store(self):
        """Each store is a separate business: a store with no phone, address, licence, GSTIN or footer of its own prints none.
        The main store's are never used instead."""
        self.o.patch("/api/store/", {"clinic": {"name": "Sample Homeo Shop", "phone": "0000000001", "address": "Main Road", "licence": "HOM-LIC-1",
                                                "gstin": "22AAAAA0000A1Z5", "footer": "Main footer"},
                                    "stores": [{"system": ALLO, "name": "Sample Chemist"}]}, format="json")
        by = {s["system"]: s for s in self.o.get("/api/store/").data["stores"]}
        self.assertEqual([by[ALLO][k] for k in ("phone", "address", "licence", "gstin", "footer")], [""] * 5)
        self.assertNotIn("printPhone", by[ALLO])  # there is no "what is printed instead" any more
        self.assertNotIn("printAddress", by[ALLO])
        pharmacy = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.assertEqual([pharmacy[k] for k in ("storePhone", "storeAddress", "storeLicence", "storeGstin", "storeFooter")], [""] * 5)
        homeo = self.save(items=self.lines((self.arnica, 1))).data["bill"]  # ... and the main store's own bill still has them
        self.assertEqual([homeo[k] for k in ("storePhone", "storeAddress", "storeLicence", "storeGstin", "storeFooter")],
                         ["0000000001", "Main Road", "HOM-LIC-1", "22AAAAA0000A1Z5", "Main footer"])
        self.o.patch("/api/store/", {"stores": [{"system": ALLO, "name": "Sample Chemist", "phone": "0000000009", "address": "Market"}]}, format="json")
        again = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.assertEqual((again["storePhone"], again["storeAddress"], again["storeLicence"]), ("0000000009", "Market", ""))  # only what is filled in

    def test_a_key_that_is_left_out_stays_as_it_is(self):
        self.o.patch("/api/store/", {"stores": [{"system": AYUR, "name": "Sample Herbal House", "address": "Herb Lane", "licence": "AYU-LIC-2"}]}, format="json")
        self.o.patch("/api/store/", {"stores": [{"system": AYUR, "name": "Sample Herbal House 2"}]}, format="json")
        profile = StoreProfile.objects.get(system=AYUR)
        self.assertEqual((profile.name, profile.address, profile.licence_no), ("Sample Herbal House 2", "Herb Lane", "AYU-LIC-2"))

    def test_a_store_without_a_name_is_refused_and_the_message_says_which_store(self):
        for system, label in ((AYUR, "Ayurvedic"), (ALLO, "Pharmacy"), (ELECTRO, "Electrohomeopathic"), (HOMEO, "Homeopathic")):
            response = self.o.patch("/api/store/", {"stores": [{"system": system, "name": "   "}]}, format="json")
            self.assertEqual(response.status_code, 400, system)
            self.assertIn(f"Enter the name of the {label} store.", response.data["detail"])
        self.assertEqual(StoreProfile.objects.get(system=ALLO).name, "My Pharmacy")

    def test_nothing_is_saved_when_one_store_in_the_request_is_wrong(self):
        response = self.o.patch("/api/store/", {"clinic": {"name": "Sample Homeo Shop"},
                                                "stores": [{"system": AYUR, "name": "Sample Herbal House"}, {"system": ALLO, "name": ""}]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(StoreSettings.load().store_name, "My Homeopathic Store")
        self.assertEqual(StoreProfile.objects.get(system=AYUR).name, "My Ayurvedic Store")

    def test_a_wrong_store_a_double_entry_and_too_long_a_text_are_refused(self):
        for stores in ([{"system": "Unani", "name": "X"}], [{"name": "X"}], [{"system": AYUR, "name": "A"}, {"system": AYUR, "name": "B"}],
                       [{"system": AYUR, "name": "X" * 101}], [{"system": AYUR, "name": "X", "licence": "L" * 101}],
                       [{"system": AYUR, "name": "X", "phone": "9" * 21}], [{"system": AYUR, "name": "X", "address": "A" * 256}]):
            self.assertEqual(self.o.patch("/api/store/", {"stores": stores}, format="json").status_code, 400, stores)

    def test_changing_only_the_theme_or_the_owner_leaves_every_store_alone(self):
        self.o.patch("/api/store/", {"stores": [{"system": ELECTRO, "name": "Sample Electro Shop", "licence": "EL-1"}]}, format="json")
        self.o.patch("/api/store/", {"theme": "navy"}, format="json")
        self.o.patch("/api/store/", {"clinic": {"name": "My Homeopathic Store", "doctor": "Sample Owner"}}, format="json")
        profile = StoreProfile.objects.get(system=ELECTRO)
        self.assertEqual((profile.name, profile.licence_no), ("Sample Electro Shop", "EL-1"))

    def test_the_main_store_can_also_be_changed_through_stores(self):
        self.o.patch("/api/store/", {"stores": [{"system": HOMEO, "name": "Sample Homeo Shop", "licence": "HOM-LIC-1"}]}, format="json")
        row = StoreSettings.load()
        self.assertEqual((row.store_name, row.licence_no), ("Sample Homeo Shop", "HOM-LIC-1"))
        self.assertEqual(self.client_for_public().get("/api/public/").data["storeName"], "Sample Homeo Shop")  # the login page shows the main store

    def client_for_public(self):
        from rest_framework.test import APIClient
        return APIClient()


class DetailsOnTheBillTests(SystemsTestCase):
    def setUp(self):
        super().setUp()
        self.o.patch("/api/store/", {
            "clinic": {"name": "Sample Homeo Shop", "doctor": "Sample Owner", "phone": "0000000001", "address": "Main Road", "licence": "HOM-LIC-1",
                       "gstin": "22AAAAA0000A1Z5", "footer": "Main footer"},
            "stores": [{"system": AYUR, "name": "Sample Herbal House", "phone": "0000000002", "address": "Herb Lane", "licence": "AYU-LIC-2", "footer": "Herbs for life"},
                       {"system": ALLO, "name": "Sample Chemist", "licence": "DRUG-LIC-3", "gstin": "27BBBBB1111B1Z6"},
                       {"system": ELECTRO, "name": "Sample Electro Shop", "address": "Electro Lane"}]}, format="json")

    def printed(self, bill):
        return (bill["store"], bill["storePhone"], bill["storeAddress"], bill["storeLicence"], bill["storeGstin"], bill["storeFooter"])

    def test_each_bill_carries_the_details_of_its_own_store_and_nothing_of_another(self):
        bills = self.save(items=self.lines((self.arnica, 1), (self.ashwa, 1), (self.paracetamol, 1), (self.spagyric, 1))).data["bills"]
        self.assertEqual([self.printed(b) for b in bills], [
            ("Sample Homeo Shop", "0000000001", "Main Road", "HOM-LIC-1", "22AAAAA0000A1Z5", "Main footer"),
            ("Sample Herbal House", "0000000002", "Herb Lane", "AYU-LIC-2", "", "Herbs for life"),
            ("Sample Chemist", "", "", "DRUG-LIC-3", "27BBBBB1111B1Z6", ""),     # no phone, address or footer of its own: it prints none
            ("Sample Electro Shop", "", "Electro Lane", "", "", ""),             # only its own address
        ])

    def test_changing_a_store_later_never_changes_a_bill_that_was_already_saved(self):
        old = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.o.patch("/api/store/", {"stores": [{"system": ALLO, "name": "Renamed Chemist", "phone": "0000000009", "address": "New Road", "licence": "DRUG-LIC-NEW",
                                                 "gstin": "29CCCCC2222C1Z7", "footer": "New footer"}]}, format="json")
        again = self.o.get(f"/api/bills/{old['id']}/").data["bill"]
        self.assertEqual(self.printed(again), ("Sample Chemist", "", "", "DRUG-LIC-3", "27BBBBB1111B1Z6", ""))  # as it was when it was saved
        new = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.assertEqual(self.printed(new), ("Renamed Chemist", "0000000009", "New Road", "DRUG-LIC-NEW", "29CCCCC2222C1Z7", "New footer"))
        self.assertEqual((new["no"], old["no"]), (1002, 1001))

    def test_the_report_names_each_store_by_its_current_name(self):
        by = {r["system"]: r["store"] for r in self.o.get("/api/reports/sales/").data["bySystem"]}
        self.assertEqual(by, {HOMEO: "Sample Homeo Shop", AYUR: "Sample Herbal House", ALLO: "Sample Chemist", ELECTRO: "Sample Electro Shop"})

    def test_a_receptionist_gets_the_printed_details_in_the_save_answer_too(self):
        bill = self.save(client=self.s, items=self.lines((self.ashwa, 1))).data["bill"]
        self.assertEqual(self.printed(bill), ("Sample Herbal House", "0000000002", "Herb Lane", "AYU-LIC-2", "", "Herbs for life"))


class GstinAndFooterTests(SystemsTestCase):
    """GSTIN (optional) and a footer line (optional) of every store: saved by the Owner, copied onto each bill when it is saved."""

    def patch(self, **entry):
        return self.o.patch("/api/store/", {"stores": [{"system": ALLO, "name": "Sample Chemist", **entry}]}, format="json")

    def test_the_owner_sets_gstin_and_footer_of_every_store_and_they_come_back(self):
        response = self.o.patch("/api/store/", {
            "clinic": {"name": "Sample Homeo Shop", "gstin": "22AAAAA0000A1Z5", "footer": " Main footer "},
            "stores": [{"system": AYUR, "name": "Sample Herbal House", "gstin": "27BBBBB1111B1Z6", "footer": "Herbs for life"},
                       {"system": ELECTRO, "name": "Sample Electro Shop", "footer": "Electro footer"}]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        by = {s["system"]: s for s in response.data["stores"]}
        self.assertEqual((by[HOMEO]["gstin"], by[HOMEO]["footer"]), ("22AAAAA0000A1Z5", "Main footer"))
        self.assertEqual((by[AYUR]["gstin"], by[AYUR]["footer"]), ("27BBBBB1111B1Z6", "Herbs for life"))
        self.assertEqual((by[ALLO]["gstin"], by[ALLO]["footer"]), ("", ""))  # never filled: empty, not the main store's
        self.assertEqual((by[ELECTRO]["gstin"], by[ELECTRO]["footer"]), ("", "Electro footer"))
        self.assertEqual((response.data["clinic"]["gstin"], response.data["clinic"]["footer"]), ("22AAAAA0000A1Z5", "Main footer"))

    def test_only_the_owner_can_set_them(self):
        body = {"stores": [{"system": ALLO, "name": "Sample Chemist", "gstin": "22AAAAA0000A1Z5", "footer": "x"}]}
        self.assertEqual(self.s.patch("/api/store/", body, format="json").status_code, 403)
        self.assertEqual(StoreProfile.objects.get(system=ALLO).gstin, "")

    def test_a_gstin_is_tidied_up_and_a_wrong_one_is_refused_with_a_plain_message(self):
        self.assertEqual(self.patch(gstin=" 22aaaaa0000a1z5 ").status_code, 200)
        self.assertEqual(StoreProfile.objects.get(system=ALLO).gstin, "22AAAAA0000A1Z5")      # capital letters
        self.assertEqual(self.patch(gstin="22 AAAAA 0000 A 1Z5").status_code, 200)             # spaces dropped
        for wrong in ("123", "22AAAAA0000A1Z", "22AAAAA0000A1Z55", "AAAAAAAAAAAAAAA", "22AAAAA0000A1X5", "22AAAAA-0000A1Z5"):
            response = self.patch(gstin=wrong)
            self.assertEqual(response.status_code, 400, wrong)
            self.assertIn("Enter the GSTIN as 15 letters and numbers, like 22AAAAA0000A1Z5, or leave it empty.", response.data["detail"], wrong)
        self.assertEqual(StoreProfile.objects.get(system=ALLO).gstin, "22AAAAA0000A1Z5")  # the wrong ones changed nothing

    def test_both_are_optional_and_can_be_emptied(self):
        self.patch(gstin="22AAAAA0000A1Z5", footer="Hello")
        self.assertEqual(self.patch(gstin="", footer="").status_code, 200)
        profile = StoreProfile.objects.get(system=ALLO)
        self.assertEqual((profile.gstin, profile.footer), ("", ""))
        self.assertEqual(self.patch().status_code, 200)  # and a request that leaves them out is fine too

    def test_the_footer_has_a_limit(self):
        self.assertEqual(self.patch(footer="F" * 150).status_code, 200)
        self.assertEqual(self.patch(footer="F" * 151).status_code, 400)

    def test_a_bill_gets_the_gstin_and_footer_of_its_own_store_only_when_filled(self):
        self.o.patch("/api/store/", {"clinic": {"name": "Sample Homeo Shop", "gstin": "22AAAAA0000A1Z5", "footer": "Main footer"},
                                    "stores": [{"system": ALLO, "name": "Sample Chemist", "gstin": "27BBBBB1111B1Z6"}]}, format="json")
        bills = self.save(items=self.lines((self.arnica, 1), (self.ashwa, 1), (self.paracetamol, 1))).data["bills"]
        self.assertEqual([(b["storeGstin"], b["storeFooter"]) for b in bills],
                         [("22AAAAA0000A1Z5", "Main footer"), ("", ""), ("27BBBBB1111B1Z6", "")])

    def test_changing_them_later_never_changes_a_saved_bill(self):
        self.patch(gstin="22AAAAA0000A1Z5", footer="First footer")
        old = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.patch(gstin="27BBBBB1111B1Z6", footer="Second footer")
        again = self.o.get(f"/api/bills/{old['id']}/").data["bill"]
        self.assertEqual((again["storeGstin"], again["storeFooter"]), ("22AAAAA0000A1Z5", "First footer"))
        new = self.save(items=self.lines((self.paracetamol, 1))).data["bill"]
        self.assertEqual((new["storeGstin"], new["storeFooter"]), ("27BBBBB1111B1Z6", "Second footer"))


class NextBillNumberTests(SystemsTestCase):
    """Settings shows the next bill number of each store. It is only shown: nothing in it can be edited."""

    def next_numbers(self, client=None):
        return {s["system"]: s["nextNumber"] for s in (client or self.o).get("/api/store/").data["stores"]}

    def test_every_store_starts_at_1001(self):
        self.assertEqual(self.next_numbers(), {HOMEO: 1001, AYUR: 1001, ALLO: 1001, ELECTRO: 1001})

    def test_it_goes_up_by_itself_when_a_bill_of_that_store_is_saved_and_only_for_that_store(self):
        self.save(items=self.lines((self.arnica, 1)))
        self.save(items=self.lines((self.arnica, 1)))
        self.save(items=self.lines((self.paracetamol, 1)))
        self.assertEqual(self.next_numbers(), {HOMEO: 1003, AYUR: 1001, ALLO: 1002, ELECTRO: 1001})

    def test_it_is_exactly_the_number_the_next_bill_really_gets(self):
        self.save(items=self.lines((self.arnica, 1), (self.paracetamol, 1)))
        expected = self.next_numbers()
        bills = self.save(items=self.lines((self.arnica, 1), (self.paracetamol, 1), (self.ashwa, 1), (self.spagyric, 1))).data["bills"]
        self.assertEqual({b["system"]: b["no"] for b in bills}, expected)

    def test_looking_at_it_changes_nothing(self):
        self.save(items=self.lines((self.arnica, 1)))
        before = sorted(BillNumberCounter.objects.values_list("system", "last_number"))
        for _ in range(3):
            self.next_numbers()
        self.assertEqual(sorted(BillNumberCounter.objects.values_list("system", "last_number")), before)

    def test_it_cannot_be_changed_through_the_api(self):
        self.save(items=self.lines((self.arnica, 1)))
        body = {"clinic": {"name": "Sample Homeo Shop", "nextNumber": 5000},
                "stores": [{"system": HOMEO, "name": "Sample Homeo Shop", "nextNumber": 5000}, {"system": ALLO, "name": "Sample Chemist", "nextNumber": 9}]}
        self.assertEqual(self.o.patch("/api/store/", body, format="json").status_code, 200)
        self.assertEqual(self.next_numbers(), {HOMEO: 1002, AYUR: 1001, ALLO: 1001, ELECTRO: 1001})
        self.assertEqual(self.save(items=self.lines((self.arnica, 1))).data["bill"]["no"], 1002)

    def test_a_refused_cart_does_not_use_a_number(self):
        self.save(items=self.lines((self.arnica, 999)))
        self.assertEqual(self.next_numbers()[HOMEO], 1001)

    def test_a_receptionist_sees_it_too_and_deleting_old_bills_never_takes_it_back(self):
        self.save(items=self.lines((self.arnica, 1)))
        Bill.objects.all().delete()
        self.assertEqual(self.next_numbers(self.s)[HOMEO], 1002)


class TwoCartsAtOnceTests(TransactionTestCase):
    """Two people save a bill of the SAME store at the same moment: they get two different numbers. Two stores do not wait for each other."""

    def test_two_saves_in_the_same_store_get_two_numbers_and_in_two_stores_both_get_1001(self):
        owner = User.objects.create_user(username="owner", password="Strong#123", name="Owner", email="owner@example.com",
                                         phone="0000000001", role=User.Role.OWNER)
        homeo = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        allo = Medicine.objects.create(name="Paracetamol 500", company="Pharma Co", system=ALLO, price=Decimal("20"))
        from datetime import timedelta
        from django.utils import timezone
        for medicine in (homeo, allo):
            Batch.objects.create(medicine=medicine, batch_no="B1", qty_left=50, buy_price=Decimal("10"), expiry=timezone.localdate() + timedelta(days=300))
        results = []
        barrier = threading.Barrier(4)

        def save(medicine):
            try:
                barrier.wait(timeout=10)
                data = {"patient": "Ravi", "age": None, "address": "", "phone": "", "items": [{"medId": medicine, "qty": 1, "price": None}]}
                bill, = services.create_bills(owner, data)
                results.append((bill.system, bill.number))
            except Exception as error:  # anything is a real bug here
                results.append(("error", repr(error)))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=save, args=(m,)) for m in (homeo, homeo, allo, allo)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(sorted(results), [(ALLO, 1001), (ALLO, 1002), (HOMEO, 1001), (HOMEO, 1002)], results)
        self.assertEqual(Bill.objects.count(), 4)


class OldBackupTests(SystemsTestCase):
    """A backup made BEFORE the stores existed (no system, no store details, one bill counter) must still load, and mean the same thing."""

    def test_an_old_backup_loads_as_homeopathic_bills_with_the_counter_carrying_on(self):
        import json
        import os
        import tempfile

        from django.core.management import call_command

        old = [
            {"model": "core.storesettings", "pk": 1, "fields": {"store_name": "Old Store Name", "owner_name": "", "phone": "0000000001", "address": "Old Road",
                                                                "expiry_alert_days": 30, "bill_paper_size": "A5", "theme": "teal"}},
            {"model": "billing.billnumbercounter", "pk": 1, "fields": {"last_number": 1050}},
            {"model": "billing.bill", "pk": 1, "fields": {"number": 1001, "created_at": "2026-01-05T10:00:00Z", "patient_name": "Old Patient", "patient_age": None,
                                                         "patient_address": "", "patient_phone": "", "total": "10.00", "created_by": None,
                                                         "created_by_name": "Old Staff", "status": "paid", "cancel_reason": ""}},
        ]
        Bill.objects.all().delete()
        BillNumberCounter.objects.all().delete()
        StoreProfile.objects.all().delete()
        StoreSettings.objects.all().delete()
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "old-backup.json")
        with open(path, "w", encoding="utf-8") as backup:
            json.dump(old, backup)
        try:
            call_command("loaddata", path, verbosity=0)
        finally:
            os.remove(path)
            os.rmdir(folder)
        bill = Bill.objects.get()
        self.assertEqual((bill.system, bill.number, bill.ref), (HOMEO, 1001, "Homeopathic #1001"))
        self.assertEqual(BillNumberCounter.objects.get().system, HOMEO)
        self.assertEqual(BillNumberCounter.next_number(HOMEO), 1051)  # carries on where the old counter was
        self.assertEqual(BillNumberCounter.next_number(ALLO), 1001)   # the other stores start fresh
        self.assertEqual([i.name for i in StoreSettings.load().infos()],
                         ["Old Store Name", "My Ayurvedic Store", "My Pharmacy", "My Electrohomeopathic Store"])  # missing profiles appear by themselves
