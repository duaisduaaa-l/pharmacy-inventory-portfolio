"""The store filter of the dashboard and the sales report: All stores, or one store.

With All stores, the numbers of every store are listed (one row each). With one store chosen, everything shows only that store.
"""
from datetime import timedelta

from django.utils import timezone

from .models import Bill
from .test_systems import ALLO, AYUR, ELECTRO, HOMEO, SystemsTestCase


class StoreFilterTestCase(SystemsTestCase):
    def setUp(self):
        super().setUp()
        # Homeopathic: 7 x Rs 50 + 3 x Rs 12.50 = 387.50 (10 units)      Ayurvedic: Rs 100 (1 unit)
        # Pharmacy: 2 x Rs 20 = 40 (2 units) and later 5 x Rs 20 = 100, which is cancelled      Electrohomeopathic: Rs 150 (1 unit)
        self.save(items=self.mixed())
        self.save(items=self.lines((self.paracetamol, 5)))
        self.save(items=self.lines((self.spagyric, 1)))
        self.o.post(f"/api/bills/{Bill.objects.get(system=ALLO, number=1002).pk}/cancel/", {"reason": "Duplicate bill"}, format="json")

    def sales(self, store=None, **extra):
        query = {"system": store, **extra} if store else dict(extra)
        return self.o.get("/api/reports/sales/", query)

    def overview(self, store=None):
        return self.o.get("/api/reports/overview/", {"system": store} if store else {})


class SalesReportStoreFilterTests(StoreFilterTestCase):
    def test_all_stores_shows_every_store_and_the_total(self):
        data = self.sales().data
        self.assertEqual(data["store"], "")
        self.assertEqual([r["system"] for r in data["bySystem"]], [HOMEO, AYUR, ALLO, ELECTRO])
        self.assertEqual((data["sales"], data["bills"]), (387.5 + 100 + 40 + 150, 4))  # the cancelled bill is not counted
        self.assertEqual(round(sum(r["sales"] for r in data["bySystem"]), 2), data["sales"])

    def test_one_store_shows_only_that_stores_totals(self):
        expected = {HOMEO: (387.5, 1, 10), AYUR: (100.0, 1, 1), ALLO: (40.0, 1, 2), ELECTRO: (150.0, 1, 1)}
        for store, (sales, bills, units) in expected.items():
            data = self.sales(store).data
            self.assertEqual(data["store"], store)
            self.assertEqual((data["sales"], data["bills"], data["units"]), (sales, bills, units), store)
            self.assertEqual([r["system"] for r in data["bySystem"]], [store], store)  # "Sales by store": only this store's row
            self.assertEqual(data["bySystem"][0]["sales"], sales)
            self.assertEqual(round(sum(day["sales"] for day in data["byDay"]), 2), sales, store)
            self.assertEqual(data["average"], sales / bills)

    def test_profit_and_top_medicines_follow_the_store_too(self):
        data = self.sales(ALLO).data
        self.assertEqual(data["profit"], 2 * (20 - 10))  # buy price of every batch is 10
        self.assertEqual({t["name"]: t["system"] for t in data["top"]}, {"Paracetamol 500": ALLO})
        self.assertEqual({t["name"] for t in self.sales(HOMEO).data["top"]}, {"Arnica 30", "Nux Vomica 30"})
        self.assertEqual({t["name"] for t in self.sales().data["top"]},
                         {"Arnica 30", "Nux Vomica 30", "Ashwagandha Tablets", "Paracetamol 500", "Red Spagyric 30ml"})

    def test_the_period_before_is_compared_for_the_same_store_only(self):
        today = timezone.localdate()
        old = Bill.objects.get(system=AYUR, number=1001)  # move the Ayurvedic bill to yesterday, the day before the chosen period
        Bill.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))
        data = self.sales(AYUR, **{"from": today.isoformat(), "to": today.isoformat()}).data
        self.assertEqual((data["sales"], data["previousSales"]), (0.0, 100.0))
        data = self.sales(HOMEO, **{"from": today.isoformat(), "to": today.isoformat()}).data
        self.assertEqual((data["sales"], data["previousSales"]), (387.5, 0.0))  # the Ayurvedic bill is not in Homeopathic's comparison

    def test_a_store_that_sold_nothing_shows_zeros_and_one_row(self):
        Bill.objects.filter(system=ELECTRO).delete()
        data = self.sales(ELECTRO).data
        self.assertEqual((data["sales"], data["bills"], data["units"], data["profit"], data["top"]), (0.0, 0, 0, 0.0, []))
        self.assertEqual([(r["system"], r["sales"], r["bills"]) for r in data["bySystem"]], [(ELECTRO, 0.0, 0)])

    def test_a_cancelled_bill_is_not_counted_in_its_store_either(self):
        self.assertEqual(self.sales(ALLO).data["bills"], 1)

    def test_an_empty_filter_means_all_stores_and_a_wrong_one_is_a_plain_refusal(self):
        self.assertEqual(self.o.get("/api/reports/sales/?system=").data["bills"], 4)
        for wrong in ("Unani", "pharmacy", "homeopathic", "Pharmacy", "1", "<script>"):
            response = self.o.get("/api/reports/sales/", {"system": wrong})
            self.assertEqual(response.status_code, 400, wrong)
            self.assertEqual(response.data["detail"], "Choose one of the four stores, or all stores.", wrong)

    def test_the_report_is_for_the_owner_only_whatever_the_store(self):
        for store in ("", HOMEO, ALLO):
            self.assertEqual(self.s.get("/api/reports/sales/", {"system": store}).status_code, 403)


class DashboardStoreFilterTests(StoreFilterTestCase):
    def test_all_stores_lists_the_numbers_of_each_store(self):
        data = self.overview().data
        self.assertEqual(data["store"], "")
        self.assertEqual([(r["system"], r["label"]) for r in data["byStore"]],
                         [(HOMEO, "Homeopathic"), (AYUR, "Ayurvedic"), (ALLO, "Pharmacy"), (ELECTRO, "Electrohomeopathic")])
        self.assertEqual([r["todaySales"] for r in data["byStore"]], [387.5, 100.0, 40.0, 150.0])
        self.assertEqual([r["todayBills"] for r in data["byStore"]], [1, 1, 1, 1])
        self.assertEqual(data["todaySales"], sum(r["todaySales"] for r in data["byStore"]))
        self.assertEqual(data["monthSales"], sum(r["monthSales"] for r in data["byStore"]))
        self.assertEqual([r["store"] for r in data["byStore"]][2], "My Pharmacy")

    def test_one_store_shows_only_that_stores_numbers_everywhere_on_the_dashboard(self):
        data = self.overview(ALLO).data
        self.assertEqual(data["store"], ALLO)
        self.assertEqual((data["todaySales"], data["todayBills"], data["monthSales"], data["monthBills"]), (40.0, 1, 40.0, 1))
        self.assertEqual([r["system"] for r in data["byStore"]], [ALLO])
        self.assertEqual(data["byStore"][0]["todaySales"], 40.0)
        self.assertEqual(round(sum(day["sales"] for day in data["week"]), 2), 40.0)
        self.assertEqual(data["week"][-1]["sales"], 40.0)  # today

    def test_the_cancel_requests_waiting_are_the_stores_own(self):
        pharmacy = Bill.objects.get(system=ALLO, number=1001)
        self.s.post(f"/api/bills/{pharmacy.pk}/cancel-request/", {"reason": "Wrong medicine given"}, format="json")
        ayurvedic = Bill.objects.get(system=AYUR, number=1001)
        self.s.post(f"/api/bills/{ayurvedic.pk}/cancel-request/", {"reason": "Wrong medicine given"}, format="json")
        self.assertEqual(self.overview().data["cancelRequests"], 2)
        self.assertEqual(self.overview(ALLO).data["cancelRequests"], 1)
        self.assertEqual(self.overview(HOMEO).data["cancelRequests"], 0)

    def test_a_bill_of_last_month_is_in_no_store_totals_of_this_month(self):
        old = Bill.objects.get(system=HOMEO, number=1001)
        Bill.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))
        data = self.overview(HOMEO).data
        self.assertEqual((data["todaySales"], data["monthSales"]), (0.0, 0.0))

    def test_without_any_filter_the_answer_is_what_it_was_before_plus_the_store_rows(self):
        data = self.overview().data
        for key in ("todaySales", "todayBills", "monthSales", "monthBills", "week", "cancelRequests", "recentActivity", "byStore", "store"):
            self.assertIn(key, data)
        self.assertEqual(len(data["week"]), 7)

    def test_a_wrong_store_is_refused_and_a_receptionist_cannot_ask_at_all(self):
        response = self.o.get("/api/reports/overview/", {"system": "Unani"})
        self.assertEqual((response.status_code, response.data["detail"]), (400, "Choose one of the four stores, or all stores."))
        for store in ("", ALLO):
            self.assertEqual(self.s.get("/api/reports/overview/", {"system": store}).status_code, 403)
