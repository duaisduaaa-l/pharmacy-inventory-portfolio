"""Bills per system: Homeopathic, Ayurvedic, Allopathic and Electrohomeopathic medicines are billed by four stores.

A cart with medicines of more than one system is split into one bill per system, in ONE transaction.
Every store has its own series of bill numbers (see test_stores.py for the numbering and the store details).
"""
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError

from core.models import ActivityLog
from inventory.models import Batch, Medicine

from . import services, test_api
from .models import Bill, BillNumberCounter

HOMEO, AYUR, ALLO, ELECTRO = "Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic"


class SystemsTestCase(test_api.BillTestCase):
    """Two Homeopathic medicines (self.arnica, self.nux), one Ayurvedic, one Allopathic and one Electrohomeopathic, each with stock."""

    def setUp(self):
        super().setUp()
        self.ashwa = Medicine.objects.create(name="Ashwagandha Tablets", company="Herbal Co", system=AYUR, price=Decimal("100.00"))
        self.paracetamol = Medicine.objects.create(name="Paracetamol 500", company="Pharma Co", system=ALLO, price=Decimal("20.00"))
        self.spagyric = Medicine.objects.create(name="Red Spagyric 30ml", company="Electro Co", system=ELECTRO, price=Decimal("150.00"))
        # Arnica has two batches, so first-expiry-first-out can be seen: 5 units expire first, then 20 more
        self.arnica_early = test_api.make_batch(self.arnica, "AR-EARLY", 5, 100)
        self.arnica_late = test_api.make_batch(self.arnica, "AR-LATE", 20, 300)
        self.nux_batch = test_api.make_batch(self.nux, "NX1", 30, 200)
        self.ashwa_batch = test_api.make_batch(self.ashwa, "AS1", 30, 200)
        self.para_batch = test_api.make_batch(self.paracetamol, "PA1", 30, 200)
        self.spagyric_batch = test_api.make_batch(self.spagyric, "SP1", 30, 200)

    def lines(self, *pairs):
        return [{"medId": str(m.pk), "qty": q} for m, q in pairs]

    def mixed(self):
        """3 systems: Homeopathic (2 lines), Ayurvedic (1), Allopathic (1). Typed in a mixed order on purpose."""
        return self.lines((self.paracetamol, 2), (self.arnica, 7), (self.ashwa, 1), (self.nux, 3))

    def stock(self):
        return {b.batch_no: Batch.objects.get(pk=b.pk).qty_left for b in
                (self.arnica_early, self.arnica_late, self.nux_batch, self.ashwa_batch, self.para_batch)}

    def refs(self, response):
        """The bills of a list answer as (store, number) pairs, sorted."""
        return sorted((b["system"], b["no"]) for b in response.data["bills"])


class OneSystemCartTests(SystemsTestCase):
    def test_every_system_is_billed_under_its_own_store_name(self):
        for medicine, system, name in ((self.arnica, HOMEO, "My Homeopathic Store"), (self.ashwa, AYUR, "My Ayurvedic Store"),
                                       (self.paracetamol, ALLO, "My Pharmacy"), (self.spagyric, ELECTRO, "My Electrohomeopathic Store")):
            response = self.save(items=self.lines((medicine, 1)))
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(len(response.data["bills"]), 1)
            self.assertEqual(response.data["bill"], response.data["bills"][0])  # `bill` is the first one: old screens keep working
            self.assertEqual((response.data["bill"]["system"], response.data["bill"]["store"]), (system, name))
            self.assertEqual(response.data["bill"]["no"], 1001)  # the first bill of every store is 1001

    def test_a_cart_of_one_system_still_makes_one_bill_and_logs_the_store_and_number(self):
        response = self.save(items=self.lines((self.arnica, 1)))
        number = response.data["bill"]["no"]
        entry = ActivityLog.objects.filter(action=ActivityLog.Action.BILL_CREATED).latest("id")
        self.assertEqual(entry.detail, f"Homeopathic #{number} for Ravi Kumar, 1 medicine, ₹50.00")  # no "from one cart" note


class MixedCartTests(SystemsTestCase):
    def test_a_mixed_cart_makes_one_bill_per_system_each_with_the_next_number_of_its_own_store(self):
        response = self.save(items=self.mixed())
        self.assertEqual(response.status_code, 201, response.data)
        bills = response.data["bills"]
        self.assertEqual([b["system"] for b in bills], [HOMEO, AYUR, ALLO])  # always this order, not the typed order
        self.assertEqual([b["store"] for b in bills], ["My Homeopathic Store", "My Ayurvedic Store", "My Pharmacy"])
        self.assertEqual([b["no"] for b in bills], [1001, 1001, 1001])  # three stores, three series: each store's first bill
        self.assertEqual(response.data["bill"]["system"], HOMEO)
        self.assertEqual([len(b["items"]) for b in bills], [2, 1, 1])
        self.assertEqual([b["total"] for b in bills], [7 * 50.0 + 3 * 12.5, 100.0, 40.0])
        for bill in bills:  # the same patient on every bill
            self.assertEqual((bill["patient"], bill["age"], bill["address"], bill["phone"]), ("Ravi Kumar", "34", "Main Road", "0000000001"))
        self.assertEqual(Bill.objects.count(), 3)
        second = self.save(items=self.mixed())  # the next cart: 1002 in each store
        self.assertEqual([b["no"] for b in second.data["bills"]], [1002, 1002, 1002])

    def test_a_cart_with_all_four_systems_makes_four_bills(self):
        response = self.save(items=self.lines((self.spagyric, 1), (self.paracetamol, 1), (self.arnica, 1), (self.ashwa, 1)))
        self.assertEqual([(b["system"], b["no"]) for b in response.data["bills"]], [(HOMEO, 1001), (AYUR, 1001), (ALLO, 1001), (ELECTRO, 1001)])
        self.assertEqual(response.data["bills"][3]["store"], "My Electrohomeopathic Store")
        details = list(ActivityLog.objects.filter(action=ActivityLog.Action.BILL_CREATED).order_by("id").values_list("detail", flat=True))
        self.assertTrue(details[3].startswith("Electrohomeopathic #1001 for Ravi Kumar"), details[3])
        self.assertTrue(details[3].endswith("[Electrohomeopathic, bill 4 of 4 from one cart]"), details[3])

    def test_each_line_lands_on_the_bill_of_its_own_system(self):
        self.save(items=self.mixed())
        names = {b.system: sorted(i.medicine_name for i in b.items.all()) for b in Bill.objects.all()}
        self.assertEqual(names, {HOMEO: ["Arnica 30", "Nux Vomica 30"], AYUR: ["Ashwagandha Tablets"], ALLO: ["Paracetamol 500"]})

    def test_stock_goes_down_first_expiry_first_in_every_system(self):
        self.save(items=self.mixed())
        # 7 Arnica: the 5 that expire first, then 2 from the later batch
        self.assertEqual(self.stock(), {"AR-EARLY": 0, "AR-LATE": 18, "NX1": 27, "AS1": 29, "PA1": 28})
        arnica_bill = Bill.objects.get(system=HOMEO)
        taken = [(a.batch.batch_no, a.qty) for item in arnica_bill.items.all() if item.medicine_name == "Arnica 30" for a in item.allocations.all()]
        self.assertEqual(taken, [("AR-EARLY", 5), ("AR-LATE", 2)])

    def test_the_activity_log_has_one_line_per_bill_with_the_store_and_number_and_how_many_bills(self):
        self.save(items=self.mixed())
        details = list(ActivityLog.objects.filter(action=ActivityLog.Action.BILL_CREATED).order_by("id").values_list("detail", flat=True))
        self.assertEqual(len(details), 3)
        self.assertTrue(details[0].startswith("Homeopathic #1001 for Ravi Kumar"), details[0])
        self.assertTrue(details[1].startswith("Ayurvedic #1001 for Ravi Kumar"), details[1])
        self.assertTrue(details[2].startswith("Pharmacy #1001 for Ravi Kumar"), details[2])  # the Allopathic store is called Pharmacy
        self.assertTrue(details[0].endswith("[Homeopathic, bill 1 of 3 from one cart]"), details[0])
        self.assertTrue(details[1].endswith("[Ayurvedic, bill 2 of 3 from one cart]"), details[1])
        self.assertTrue(details[2].endswith("[Allopathic, bill 3 of 3 from one cart]"), details[2])

    def test_two_systems_make_two_bills(self):
        response = self.save(items=self.lines((self.arnica, 1), (self.paracetamol, 1)))
        self.assertEqual([b["system"] for b in response.data["bills"]], [HOMEO, ALLO])

    def test_the_system_is_read_when_the_bill_is_saved_not_when_the_line_was_added(self):
        """If the Owner moves a medicine to another system while a cart is open, the bill follows the medicine's current system."""
        Medicine.objects.filter(pk=self.nux.pk).update(system=AYUR)
        response = self.save(items=self.lines((self.arnica, 1), (self.nux, 1)))
        self.assertEqual([(b["system"], [i["name"] for i in b["items"]]) for b in response.data["bills"]],
                         [(HOMEO, ["Arnica 30"]), (AYUR, ["Nux Vomica 30"])])


class AllOrNothingTests(SystemsTestCase):
    def counters(self):
        return {c.system: c.last_number for c in BillNumberCounter.objects.all()}

    def assert_nothing_happened(self, stock_before):
        self.assertEqual(Bill.objects.count(), 0)
        self.assertEqual(self.stock(), stock_before)
        self.assertTrue(all(last == BillNumberCounter.FIRST_NUMBER - 1 for last in self.counters().values()), self.counters())  # no number used up
        self.assertFalse(ActivityLog.objects.filter(action=ActivityLog.Action.BILL_CREATED).exists())

    def test_if_the_last_system_is_short_of_stock_no_bill_is_saved_at_all(self):
        before = self.stock()
        response = self.save(items=self.lines((self.arnica, 2), (self.ashwa, 1), (self.paracetamol, 31)))  # only 30 Paracetamol
        self.assertEqual(response.status_code, 400)
        self.assertIn("Not enough stock for Paracetamol 500", response.data["detail"])
        self.assert_nothing_happened(before)

    def test_if_the_first_system_is_short_of_stock_no_bill_is_saved_at_all(self):
        before = self.stock()
        response = self.save(items=self.lines((self.arnica, 26), (self.ashwa, 1), (self.paracetamol, 1)))  # only 25 Arnica
        self.assertEqual(response.status_code, 400)
        self.assert_nothing_happened(before)

    def test_a_changed_price_in_one_system_stops_the_whole_cart(self):
        before = self.stock()
        items = self.lines((self.arnica, 1), (self.paracetamol, 1))
        items[1]["price"] = "19.00"  # the screen showed 19, the server's price is 20
        response = self.save(items=items)
        self.assertEqual(response.status_code, 400)
        self.assertIn("price of Paracetamol 500 changed", response.data["detail"])
        self.assert_nothing_happened(before)

    def test_a_failure_while_writing_the_second_bill_undoes_the_first_one_too(self):
        """Not only checks before saving: even a crash in the middle leaves no half-saved cart behind."""
        before = self.stock()
        original = BillNumberCounter.next_number
        calls = []

        def second_call_fails(system):
            calls.append(system)
            if len(calls) == 2:
                raise RuntimeError("disk full")
            return original(system)

        data = {"patient": "Ravi Kumar", "age": None, "address": "", "phone": "",
                "items": [{"medId": self.arnica, "qty": 1, "price": None}, {"medId": self.ashwa, "qty": 1, "price": None},
                          {"medId": self.paracetamol, "qty": 1, "price": None}]}
        with mock.patch.object(BillNumberCounter, "next_number", side_effect=second_call_fails):
            with self.assertRaises(RuntimeError):
                services.create_bills(self.staff, data)
        self.assertEqual(calls, [HOMEO, AYUR])  # the first bill WAS written when the second one failed
        self.assert_nothing_happened(before)

    def test_the_numbers_after_a_refused_cart_are_still_1001(self):
        self.save(items=self.lines((self.arnica, 26), (self.ashwa, 1)))
        response = self.save(items=self.lines((self.arnica, 1), (self.ashwa, 1)))
        self.assertEqual([(b["system"], b["no"]) for b in response.data["bills"]], [(HOMEO, 1001), (AYUR, 1001)])


class CancelPerBillTests(SystemsTestCase):
    def test_the_owner_cancels_one_bill_of_a_cart_and_only_its_stock_comes_back(self):
        bills = self.save(items=self.mixed()).data["bills"]
        ashwa_bill = next(b for b in bills if b["system"] == AYUR)
        response = self.o.post(f"/api/bills/{ashwa_bill['id']}/cancel/", {"reason": "Wrong medicine given"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(sorted(b.status for b in Bill.objects.all()), ["cancelled", "paid", "paid"])
        self.assertEqual(self.stock(), {"AR-EARLY": 0, "AR-LATE": 18, "NX1": 27, "AS1": 30, "PA1": 28})  # only Ashwagandha is back
        self.assertIn("Ayurvedic #1001 cancelled", ActivityLog.objects.filter(action=ActivityLog.Action.BILL_CANCELLED).latest("id").detail)

    def test_a_receptionist_asks_to_cancel_each_bill_on_its_own(self):
        bills = self.save(items=self.mixed()).data["bills"]
        response = self.s.post(f"/api/bills/{bills[2]['id']}/cancel-request/", {"reason": "Duplicate bill"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual({b.system: b.status for b in Bill.objects.all()}, {HOMEO: "paid", AYUR: "paid", ALLO: "cancel_requested"})
        self.assertIn("Asked to cancel Pharmacy #1001", ActivityLog.objects.filter(action=ActivityLog.Action.CANCEL_REQUEST).latest("id").detail)


class ReceptionistSeesNoBuyPriceTests(SystemsTestCase):
    def test_the_answer_for_a_mixed_cart_has_no_buy_price_for_a_receptionist_but_has_it_for_the_owner(self):
        for client, sees in ((self.s, False), (self.o, True)):
            Batch.objects.filter(pk__in=[self.arnica_late.pk, self.para_batch.pk]).update(qty_left=20)
            response = self.save(client=client, items=self.lines((self.arnica, 1), (self.ashwa, 1), (self.paracetamol, 1), (self.spagyric, 1)))
            self.assertEqual(response.status_code, 201)
            self.assertEqual(len(response.data["bills"]), 4)
            self.assertEqual(len(response.data["batches"]), 4)
            for batch in response.data["batches"]:
                self.assertEqual("buy" in batch, sees, batch)
            self.assertNotIn("buy", str([b for b in response.data["bills"]]).replace("buy_", ""))  # a bill never carries it


class FiltersTests(SystemsTestCase):
    def setUp(self):
        super().setUp()
        self.save(items=self.mixed())                                # Homeopathic #1001, Ayurvedic #1001, Pharmacy #1001
        self.save(items=self.lines((self.paracetamol, 1)))           # Pharmacy #1002
        self.save(items=self.lines((self.spagyric, 1)))              # Electrohomeopathic #1001

    ALL = [(ALLO, 1001), (ALLO, 1002), (AYUR, 1001), (ELECTRO, 1001), (HOMEO, 1001)]

    def test_bills_can_be_filtered_by_system(self):
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Homeopathic")), [(HOMEO, 1001)])
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Ayurvedic")), [(AYUR, 1001)])
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Allopathic")), [(ALLO, 1001), (ALLO, 1002)])
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Electrohomeopathic")), [(ELECTRO, 1001)])
        self.assertEqual(self.o.get("/api/bills/?system=Allopathic").data["count"], 2)

    def test_no_filter_or_an_unknown_one_means_every_system(self):
        self.assertEqual(self.refs(self.o.get("/api/bills/")), self.ALL)
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Unani")), self.ALL)
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=")), self.ALL)

    def test_the_filter_works_together_with_the_other_filters(self):
        pharmacy_second = Bill.objects.get(system=ALLO, number=1002)
        self.o.post(f"/api/bills/{pharmacy_second.pk}/cancel/", {"reason": "Duplicate bill"}, format="json")
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Allopathic&status=cancelled")), [(ALLO, 1002)])
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Allopathic&status=paid")), [(ALLO, 1001)])
        self.assertEqual(self.refs(self.o.get("/api/bills/?system=Allopathic&q=1002")), [(ALLO, 1002)])

    def test_a_receptionist_can_filter_todays_bills_too(self):
        self.assertEqual(self.refs(self.s.get("/api/bills/?system=Ayurvedic")), [(AYUR, 1001)])

    def test_bills_history_summary_counts_only_the_chosen_system(self):
        def counts(query):
            years = self.o.get("/api/bills/summary/" + query).data["years"]
            return years[0]["count"], round(years[0]["total"], 2)

        self.assertEqual(counts(""), (5, 7 * 50 + 3 * 12.5 + 100 + 40 + 20 + 150.0))
        self.assertEqual(counts("?system=Allopathic"), (2, 60.0))
        self.assertEqual(counts("?system=Ayurvedic"), (1, 100.0))
        self.assertEqual(counts("?system=Electrohomeopathic"), (1, 150.0))

    def test_every_bill_carries_its_system_and_store_name(self):
        for bill in self.o.get("/api/bills/").data["bills"]:
            self.assertIn(bill["system"], (HOMEO, AYUR, ALLO, ELECTRO))
            self.assertTrue(bill["store"])
        self.assertEqual(self.o.get(f"/api/bills/{Bill.objects.get(system=AYUR).pk}/").data["bill"]["store"], "My Ayurvedic Store")


class ReportPerSystemTests(SystemsTestCase):
    def test_the_sales_report_has_a_row_for_each_system_and_does_not_count_cancelled_bills(self):
        self.save(items=self.mixed())
        self.save(items=self.lines((self.paracetamol, 5)))  # Pharmacy #1002: Rs 100
        self.o.post(f"/api/bills/{Bill.objects.get(system=ALLO, number=1002).pk}/cancel/", {"reason": "Duplicate bill"}, format="json")
        data = self.o.get("/api/reports/sales/").data
        by = {row["system"]: row for row in data["bySystem"]}
        self.assertEqual([row["system"] for row in data["bySystem"]], [HOMEO, AYUR, ALLO, ELECTRO])
        self.assertEqual((by[HOMEO]["sales"], by[HOMEO]["bills"], by[HOMEO]["units"]), (387.5, 1, 10))
        self.assertEqual((by[AYUR]["sales"], by[AYUR]["bills"], by[AYUR]["units"]), (100.0, 1, 1))
        self.assertEqual((by[ALLO]["sales"], by[ALLO]["bills"], by[ALLO]["units"]), (40.0, 1, 2))  # the cancelled bill is not here
        self.assertEqual(by[HOMEO]["store"], "My Homeopathic Store")
        self.assertEqual(round(sum(r["sales"] for r in data["bySystem"]), 2), data["sales"])
        self.assertEqual(sum(r["bills"] for r in data["bySystem"]), data["bills"])
        # profit per system adds up to the total profit (buy price of every batch is 10)
        self.assertAlmostEqual(sum(r["profit"] for r in data["bySystem"]), data["profit"], places=2)
        self.assertEqual(by[HOMEO]["profit"], 7 * (50 - 10) + 3 * (12.5 - 10))

    def test_a_system_that_sold_nothing_still_has_a_row_with_zeros(self):
        self.save(items=self.lines((self.arnica, 1)))
        by = {row["system"]: row for row in self.o.get("/api/reports/sales/").data["bySystem"]}
        for system in (AYUR, ALLO, ELECTRO):
            self.assertEqual((by[system]["sales"], by[system]["bills"], by[system]["units"], by[system]["profit"]), (0.0, 0, 0, 0.0), system)

    def test_the_top_medicines_say_which_system_they_belong_to(self):
        self.save(items=self.mixed())
        top = {row["name"]: row["system"] for row in self.o.get("/api/reports/sales/").data["top"]}
        self.assertEqual(top, {"Arnica 30": HOMEO, "Nux Vomica 30": HOMEO, "Ashwagandha Tablets": AYUR, "Paracetamol 500": ALLO})

    def test_the_report_is_for_the_owner_only(self):
        self.assertEqual(self.s.get("/api/reports/sales/").status_code, 403)


class ServiceOnlyTests(SystemsTestCase):
    def test_create_bills_returns_the_bills_in_the_fixed_order(self):
        data = {"patient": "Ravi Kumar", "age": None, "address": "", "phone": "",
                "items": [{"medId": self.spagyric, "qty": 1, "price": None}, {"medId": self.paracetamol, "qty": 1, "price": None},
                          {"medId": self.ashwa, "qty": 1, "price": None}, {"medId": self.arnica, "qty": 1, "price": None}]}
        bills = services.create_bills(self.staff, data)
        self.assertEqual([b.system for b in bills], [HOMEO, AYUR, ALLO, ELECTRO])
        self.assertEqual([b.number for b in bills], [1001, 1001, 1001, 1001])
        self.assertEqual([b.ref for b in bills], ["Homeopathic #1001", "Ayurvedic #1001", "Pharmacy #1001", "Electrohomeopathic #1001"])

    def test_a_refused_cart_raises_a_plain_validation_error(self):
        with self.assertRaises(ValidationError):
            services.create_bills(self.staff, {"patient": "X", "age": None, "address": "", "phone": "",
                                               "items": [{"medId": self.arnica, "qty": 999, "price": None}]})
