"""Tests for Bills History (summary tree, search, filters), the Dashboard overview and the Reports."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from inventory.models import Batch, Dealer, Medicine

from .models import Bill
from .test_api import client_for, make_batch, make_user


def at(day, hour=11):
    """A moment on the given store day."""
    return timezone.make_aware(datetime.combine(day, time(hour, 0)))


class HistoryTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = client_for(self.owner), client_for(self.staff)
        self.arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        self.nux = Medicine.objects.create(name="Nux Vomica 30", company="DemoCo", price=Decimal("30"))
        self.today = timezone.localdate()

    def sell(self, patient="Ravi", items=None, on=None, client=None, phone=""):
        """Save a bill through the API, then move it to the wanted day."""
        items = items or [{"medId": str(self.arnica.pk), "qty": 1}]
        response = (client or self.s).post("/api/bills/", {"patient": patient, "phone": phone, "items": items}, format="json")
        assert response.status_code == 201, response.data
        bill = Bill.objects.get(pk=response.data["bill"]["id"])
        if on:
            Bill.objects.filter(pk=bill.pk).update(created_at=at(on))
            bill.refresh_from_db()
        return bill


class BillSummaryTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        make_batch(self.arnica, "A1", 1000, 300)
        make_batch(self.nux, "N1", 1000, 300)

    def test_tree_groups_by_year_month_and_date_with_counts_and_totals(self):
        self.sell(on=self.today.replace(year=self.today.year - 1, month=3, day=10))
        d1, d2 = self.today - timedelta(days=40), self.today - timedelta(days=39)
        self.sell(on=d1), self.sell(on=d1, items=[{"medId": str(self.arnica.pk), "qty": 2}]), self.sell(on=d2)
        data = self.o.get("/api/bills/summary/").data
        years = data["years"]
        self.assertEqual([y["year"] for y in years], sorted({d1.year, d2.year, self.today.year - 1}, reverse=True))
        all_days = [(d["date"], d["count"], d["total"]) for y in years for m in y["months"] for d in m["days"]]
        self.assertIn((d1.isoformat(), 2, 150.0), all_days)  # 50 + 100
        self.assertIn((d2.isoformat(), 1, 50.0), all_days)
        # a year / month adds up its dates
        for y in years:
            self.assertEqual(y["count"], sum(m["count"] for m in y["months"]))
            for m in y["months"]:
                self.assertEqual(m["total"], sum(d["total"] for d in m["days"]))
        # newest first at every level
        for y in years:
            self.assertEqual([m["month"] for m in y["months"]], sorted((m["month"] for m in y["months"]), reverse=True))
            for m in y["months"]:
                self.assertEqual([d["date"] for d in m["days"]], sorted((d["date"] for d in m["days"]), reverse=True))

    def test_cancelled_bills_are_counted_but_their_money_is_not(self):
        keep, gone = self.sell(), self.sell(items=[{"medId": str(self.arnica.pk), "qty": 3}])
        self.o.post(f"/api/bills/{gone.pk}/cancel/", {"reason": "Mistake"}, format="json")
        day = self.o.get("/api/bills/summary/").data["years"][0]["months"][0]["days"][0]
        self.assertEqual((day["count"], day["total"]), (2, 50.0))

    def test_cancel_requests_are_flagged_on_the_day_and_counted(self):
        bill = self.sell()
        self.sell(patient="Other")
        self.s.post(f"/api/bills/{bill.pk}/cancel-request/", {"reason": "Wrong medicine"}, format="json")
        data = self.o.get("/api/bills/summary/").data
        self.assertEqual(data["requests"], 1)
        year = data["years"][0]
        self.assertEqual((year["requests"], year["months"][0]["requests"], year["months"][0]["days"][0]["requests"]), (1, 1, 1))

    def test_summary_follows_the_search_and_filters(self):
        self.sell(patient="Gurpreet Kaur", on=self.today - timedelta(days=30))
        self.sell(patient="Ramesh Kumar")
        by_name = self.o.get("/api/bills/summary/?q=gurpreet").data["years"]
        self.assertEqual(sum(y["count"] for y in by_name), 1)
        week = self.o.get("/api/bills/summary/?when=7").data["years"]
        self.assertEqual(sum(y["count"] for y in week), 1)
        self.assertEqual(self.o.get("/api/bills/summary/?status=cancelled").data["years"], [])

    def test_days_use_the_store_time_zone_not_utc(self):
        # 00:30 IST on the 15th is still the 14th in UTC; it must be listed under the 15th.
        bill = self.sell()
        Bill.objects.filter(pk=bill.pk).update(created_at=timezone.make_aware(datetime.combine(self.today, time(0, 30))))
        days = [d["date"] for y in self.o.get("/api/bills/summary/").data["years"] for m in y["months"] for d in m["days"]]
        self.assertEqual(days, [self.today.isoformat()])

    def test_owner_only(self):
        self.assertEqual(self.s.get("/api/bills/summary/").status_code, 403)
        self.assertEqual(APIClient().get("/api/bills/summary/").status_code, 401)


class BillSearchTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        make_batch(self.arnica, "A1", 1000, 300)
        self.b1 = self.sell(patient="Gurpreet Kaur", phone="00000 55555", on=self.today - timedelta(days=20))
        self.b2 = self.sell(patient="Ramesh Kumar", on=self.today - timedelta(days=3))
        self.b3 = self.sell(patient="Sunita Devi")
        self.o.post(f"/api/bills/{self.b2.pk}/cancel/", {"reason": "Mistake"}, format="json")
        self.s.post(f"/api/bills/{self.b3.pk}/cancel-request/", {"reason": "Wrong"}, format="json")

    def names(self, query):
        response = self.o.get("/api/bills/" + query)
        self.assertEqual(response.status_code, 200)
        return [b["patient"] for b in response.data["bills"]]

    def test_search_by_patient_number_or_phone(self):
        self.assertEqual(self.names("?q=gurpreet"), ["Gurpreet Kaur"])
        self.assertEqual(self.names("?q=KUMAR"), ["Ramesh Kumar"])
        self.assertEqual(self.names(f"?q={self.b3.number}"), ["Sunita Devi"])
        self.assertEqual(self.names(f"?q=%23{self.b3.number}"), ["Sunita Devi"])  # "#1003" works too
        self.assertEqual(self.names("?q=55555"), ["Gurpreet Kaur"])
        self.assertEqual(self.names("?q=nobody"), [])

    def test_status_and_date_filters(self):
        self.assertEqual(self.names("?status=paid"), ["Gurpreet Kaur"])
        self.assertEqual(self.names("?status=cancel_req"), ["Sunita Devi"])
        self.assertEqual(self.names("?status=cancelled"), ["Ramesh Kumar"])
        self.assertEqual(self.names("?when=today"), ["Sunita Devi"])
        self.assertEqual(self.names("?when=7"), ["Sunita Devi", "Ramesh Kumar"])
        day = (self.today - timedelta(days=20)).isoformat()
        self.assertEqual(self.names(f"?date={day}"), ["Gurpreet Kaur"])
        self.assertEqual(self.names(f"?from={day}&to={day}"), ["Gurpreet Kaur"])

    def test_count_and_limit(self):
        data = self.o.get("/api/bills/?limit=2").data
        self.assertEqual((len(data["bills"]), data["count"]), (2, 3))
        self.assertEqual(len(self.o.get("/api/bills/?limit=2&offset=2").data["bills"]), 1)
        self.assertEqual(len(self.o.get("/api/bills/?limit=abc").data["bills"]), 3)

    def test_receptionist_search_never_goes_past_today(self):
        self.assertEqual([b["patient"] for b in self.s.get("/api/bills/?q=gurpreet").data["bills"]], [])
        self.assertEqual([b["patient"] for b in self.s.get("/api/bills/?q=sunita").data["bills"]], ["Sunita Devi"])
        self.assertEqual(self.s.get(f"/api/bills/?date={(self.today - timedelta(days=20)).isoformat()}").data["count"], 0)


class OverviewTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        make_batch(self.arnica, "A1", 1000, 300)

    def test_today_month_week_and_cancel_requests(self):
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 2}])                    # today, 100
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 1}], on=self.today - timedelta(days=2))  # 50
        old = self.today - timedelta(days=75)
        self.sell(on=old)                                                              # outside this month and week
        cancelled = self.sell(items=[{"medId": str(self.arnica.pk), "qty": 4}])
        self.o.post(f"/api/bills/{cancelled.pk}/cancel/", {"reason": "Mistake"}, format="json")  # never counted
        waiting = self.sell(items=[{"medId": str(self.arnica.pk), "qty": 1}])          # still counts
        self.s.post(f"/api/bills/{waiting.pk}/cancel-request/", {"reason": "Wrong"}, format="json")
        data = self.o.get("/api/reports/overview/").data
        self.assertEqual((data["todaySales"], data["todayBills"]), (150.0, 2))
        in_month = [b for b in (self.today, self.today - timedelta(days=2)) if b.month == self.today.month]
        self.assertEqual(data["monthSales"], 150.0 + (50.0 if len(in_month) == 2 else 0))
        self.assertEqual([w["date"] for w in data["week"]], [(self.today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)])
        self.assertEqual((data["week"][-1]["sales"], data["week"][-3]["sales"], data["week"][0]["sales"]), (150.0, 50.0, 0.0))
        self.assertEqual(data["cancelRequests"], 1)

    def test_empty_store(self):
        Bill.objects.all().delete()
        data = self.o.get("/api/reports/overview/").data
        self.assertEqual((data["todaySales"], data["monthSales"], data["cancelRequests"], len(data["week"])), (0.0, 0.0, 0, 7))


class SalesReportTests(HistoryTestCase):
    def setUp(self):
        super().setUp()
        # Arnica: bought at 20, sold at 50. Nux: bought at 10, sold at 30.
        self.dealer = Dealer.objects.create(name="D")
        Batch.objects.create(medicine=self.arnica, batch_no="A1", qty_left=100, buy_price=Decimal("20"), expiry=self.today + timedelta(days=100))
        Batch.objects.create(medicine=self.arnica, batch_no="A2", qty_left=100, buy_price=Decimal("30"), expiry=self.today + timedelta(days=400))
        Batch.objects.create(medicine=self.nux, batch_no="N1", qty_left=100, buy_price=Decimal("10"), expiry=self.today + timedelta(days=100))

    def report(self, query=""):
        response = self.o.get("/api/reports/sales/" + query)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_totals_average_units_top_medicines(self):
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 2}, {"medId": str(self.nux.pk), "qty": 1}])   # 100 + 30
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 1}])                                          # 50
        data = self.report(f"?from={self.today.isoformat()}&to={self.today.isoformat()}")
        self.assertEqual((data["sales"], data["bills"], data["units"], data["average"]), (180.0, 2, 4, 90.0))
        self.assertEqual([(t["name"], t["units"], t["amount"]) for t in data["top"]], [("Arnica 30", 3, 150.0), ("Nux Vomica 30", 1, 30.0)])
        self.assertEqual(data["byDay"], [{"date": self.today.isoformat(), "sales": 180.0}])

    def test_profit_uses_the_buy_price_of_the_batch_each_unit_came_from(self):
        # 100 units of A1 (cost 20) go first, then A2 (cost 30): sell 102 units = 100 x (50-20) + 2 x (50-30)
        Batch.objects.filter(batch_no="A1").update(qty_left=100)
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 102}])
        self.assertEqual(self.report()["profit"], 100 * 30 + 2 * 20)

    def test_cancelled_bills_do_not_count_but_a_pending_cancel_request_still_does(self):
        gone = self.sell(items=[{"medId": str(self.arnica.pk), "qty": 3}])
        self.o.post(f"/api/bills/{gone.pk}/cancel/", {"reason": "Mistake"}, format="json")
        waiting = self.sell(items=[{"medId": str(self.arnica.pk), "qty": 1}])
        self.s.post(f"/api/bills/{waiting.pk}/cancel-request/", {"reason": "Wrong"}, format="json")
        data = self.report()
        self.assertEqual((data["sales"], data["bills"], data["profit"]), (50.0, 1, 30.0))

    def test_old_price_is_used_after_the_price_changes(self):
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 1}])
        self.arnica.price = Decimal("80")
        self.arnica.save()
        self.sell(items=[{"medId": str(self.arnica.pk), "qty": 1}])
        self.assertEqual(self.report()["sales"], 130.0)

    def test_default_period_is_this_month_and_previous_period_is_the_same_length_before(self):
        first = self.today.replace(day=1)
        previous_day = first - timedelta(days=1)
        self.sell(on=previous_day)
        self.sell()
        data = self.report()
        self.assertEqual((data["from"], data["to"]), (first.isoformat(), self.today.isoformat()))
        length = (self.today - first).days + 1
        prev_start = previous_day - timedelta(days=length - 1)
        expected_prev = 50.0 if prev_start <= previous_day else 0.0
        self.assertEqual(data["previousSales"], expected_prev)

    def test_bad_dates(self):
        self.assertEqual(self.o.get("/api/reports/sales/?from=2026-02-10&to=2026-02-01").status_code, 400)
        self.assertEqual(self.o.get("/api/reports/sales/?from=2000-01-01&to=2026-01-01").status_code, 400)
        self.assertEqual(self.o.get("/api/reports/sales/?from=junk").status_code, 200)  # ignored: this month

    def test_empty_period(self):
        data = self.report("?from=2020-01-01&to=2020-01-31")
        self.assertEqual((data["sales"], data["bills"], data["average"], data["profit"], data["top"], data["byDay"]), (0.0, 0, 0.0, 0.0, [], []))


class RoleMatrixTests(HistoryTestCase):
    def test_every_owner_report_endpoint(self):
        urls = ["/api/reports/overview/", "/api/reports/sales/", "/api/bills/summary/", "/api/dealers/dues/", "/api/purchases/"]
        for url in urls:
            self.assertEqual(APIClient().get(url).status_code, 401, url)
            self.assertEqual(self.s.get(url).status_code, 403, url)
            self.assertEqual(self.o.get(url).status_code, 200, url)
        self.staff.must_change_password = True
        self.staff.save()
        for url in urls:
            self.assertEqual(client_for(self.staff).get(url).status_code, 403, url)
