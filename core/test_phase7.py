"""Tests for the Activity Log API, Delete history and Settings."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import models
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing import services
from billing import reports
from billing.models import Bill, BillNumberCounter
from inventory.models import Batch, Dealer, Medicine, Payment, Purchase, PurchaseItem

from .activity import log_activity
from .history import months_ago
from .models import ActivityLog, StoreSettings


def make_user(username, role):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role)


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


def at(day, hour=11):
    return timezone.make_aware(datetime.combine(day, time(hour, 0)))


def log_on(user, action, day, detail="", warn=False):
    """A log line on a past day. The log refuses edits, so go around it with the base QuerySet.update()."""
    entry = log_activity(user, action, detail, warn)
    models.QuerySet.update(ActivityLog.objects.filter(pk=entry.pk), time=at(day))
    return entry


class Phase7TestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = client_for(self.owner), client_for(self.staff)
        self.today = timezone.localdate()


class ActivityApiTests(Phase7TestCase):
    def setUp(self):
        super().setUp()
        self.d1, self.d2 = self.today - timedelta(days=40), self.today - timedelta(days=39)
        log_on(self.staff, "Bill created", self.d1, "Bill #1001 for Ravi, 1 medicine, ₹50.00")
        log_on(self.staff, "Bill created", self.d1, "Bill #1002 for Sunita Devi, 2 medicines, ₹90.00")
        log_on(self.owner, "Price changed", self.d2, "Arnica 30: ₹50.00 → ₹60.00", warn=True)
        log_on(self.owner, "Logged in", self.d2, "Logged in")

    def entries(self, query=""):
        response = self.o.get("/api/activity/" + query)
        self.assertEqual(response.status_code, 200)
        return response.data

    def test_entry_shape_and_newest_first(self):
        data = self.entries()
        self.assertEqual(data["count"], 4)
        first = data["entries"][0]
        self.assertEqual(set(first), {"id", "ts", "user", "role", "type", "kind", "detail", "warn"})
        self.assertEqual((first["user"], first["role"], first["type"], first["kind"]), ("Owner", "Owner", "Logged in", "gry"))
        times = [e["ts"] for e in data["entries"]]
        self.assertEqual(times, sorted(times, reverse=True))
        price = next(e for e in data["entries"] if e["type"] == "Price changed")
        self.assertEqual((price["warn"], price["kind"]), (True, "red"))

    def test_search_user_action_and_date_filters(self):
        self.assertEqual([e["detail"] for e in self.entries("?q=sunita")["entries"]], ["Bill #1002 for Sunita Devi, 2 medicines, ₹90.00"])
        self.assertEqual(self.entries("?q=price")["count"], 1)  # matches the action name
        self.assertEqual(self.entries("?user=Staff1")["count"], 2)
        self.assertEqual(self.entries("?action=Bill%20created")["count"], 2)
        self.assertEqual(self.entries(f"?date={self.d2.isoformat()}")["count"], 2)
        self.assertEqual(self.entries(f"?from={self.d2.isoformat()}")["count"], 2)
        self.assertEqual(self.entries(f"?to={self.d1.isoformat()}")["count"], 2)
        self.assertEqual(self.entries("?user=Staff1&action=Logged%20in")["count"], 0)

    def test_summary_tree_counts_and_dropdown_lists(self):
        data = self.o.get("/api/activity/summary/").data
        days = [(d["date"], d["count"], d["warns"]) for y in data["years"] for m in y["months"] for d in m["days"]]
        self.assertEqual(sorted(days), sorted([(self.d1.isoformat(), 2, 0), (self.d2.isoformat(), 2, 1)]))
        self.assertEqual(sum(y["count"] for y in data["years"]), 4)
        for y in data["years"]:
            self.assertEqual(y["count"], sum(m["count"] for m in y["months"]))
        self.assertEqual(data["users"], ["Owner", "Staff1"])
        self.assertEqual(data["types"], ["Bill created", "Logged in", "Price changed"])

    def test_summary_follows_the_filters_but_the_dropdowns_do_not(self):
        data = self.o.get("/api/activity/summary/?user=Staff1").data
        self.assertEqual(sum(y["count"] for y in data["years"]), 2)
        self.assertEqual(data["users"], ["Owner", "Staff1"])

    def test_paging(self):
        data = self.entries("?limit=3&offset=3")
        self.assertEqual((len(data["entries"]), data["count"]), (1, 4))

    def test_log_is_read_only_through_the_api(self):
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.o, method)("/api/activity/", {}, format="json").status_code, 405, method)

    def test_only_the_owner_can_read_it(self):
        for url in ("/api/activity/", "/api/activity/summary/"):
            self.assertEqual(APIClient().get(url).status_code, 401, url)
            self.assertEqual(self.s.get(url).status_code, 403, url)

    def test_dashboard_gets_the_last_five_lines(self):
        for i in range(7):
            log_activity(self.owner, "Logged in", f"line {i}")
        recent = self.o.get("/api/reports/overview/").data["recentActivity"]
        self.assertEqual([r["detail"] for r in recent], [f"line {i}" for i in (6, 5, 4, 3, 2)])


class HistorySetup(Phase7TestCase):
    """A store with old and new bills, dealer purchases (received and pending), activity and stock."""

    def setUp(self):
        super().setUp()
        self.dealer = Dealer.objects.create(name="Sharma Agency")
        self.arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        self.batch = Batch.objects.create(medicine=self.arnica, batch_no="A1", qty_left=1000, buy_price=Decimal("20"),
                                          expiry=self.today + timedelta(days=500), dealer=self.dealer)
        self.days = {"new": self.today - timedelta(days=10), "m4": self.today - timedelta(days=130),
                     "m7": self.today - timedelta(days=220), "y2": self.today - timedelta(days=500)}
        self.bills = {k: self.sell(k, d) for k, d in self.days.items()}
        # Each dealer bill is 10 x Rs 20 = Rs 200 and fully paid, so Delete history may remove it.
        self.purchases = {k: self.purchase(f"INV-{k}", d, status="received", paid="200") for k, d in self.days.items()}
        self.pending = self.purchase("ORD-1", self.today - timedelta(days=400), status="pending")
        ActivityLog.objects.all().delete()
        for key, day in self.days.items():
            log_on(self.staff, "Logged in", day, f"login {key}")

    def sell(self, name, day):
        bill, = services.create_bills(self.staff, {"patient": name, "age": None, "address": "", "phone": "",
                                                   "items": [{"medId": self.arnica, "qty": 1, "price": None}]})
        Bill.objects.filter(pk=bill.pk).update(created_at=at(day))
        return bill

    def purchase(self, bill_no, day, status, paid="0"):
        p = Purchase.objects.create(dealer=self.dealer, bill_no=bill_no, bill_date=day, status=status,
                                    expected_date=day if status == "pending" else None, amount_paid=Decimal(paid))
        PurchaseItem.objects.create(purchase=p, medicine=self.arnica, qty=10, buy_price=Decimal("20"))
        if paid != "0":
            Payment.objects.create(purchase=p, amount=Decimal(paid), date=day, mode="Cash")
        return p

    def body(self, what="all", when="ever", **extra):
        return {"what": what, "when": when, **extra}

    def preview(self, **kw):
        response = self.o.post("/api/history/preview/", self.body(**kw), format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def delete(self, confirm=True, **kw):
        return self.o.post("/api/history/delete/", self.body(confirm=confirm, **kw), format="json")


class DeleteHistoryTests(HistorySetup):
    def test_preview_counts_and_deletes_nothing(self):
        data = self.preview(what="all", when="3")
        self.assertEqual((data["bills"], data["activity"], data["purchases"]), (3, 3, 3))  # all but the newest
        self.assertEqual(data["label"], "older than 3 months")
        self.assertEqual((Bill.objects.count(), Purchase.objects.count()), (4, 5))

    def test_periods(self):
        self.assertEqual(self.preview(what="bills", when="3")["bills"], 3)
        self.assertEqual(self.preview(what="bills", when="6")["bills"], 2)   # 220 and 500 days old
        self.assertEqual(self.preview(what="bills", when="12")["bills"], 1)  # only the 500-day-old one
        self.assertEqual(self.preview(what="bills", when="12")["label"], "older than 1 year")
        self.assertEqual(self.preview(what="bills", when="ever")["bills"], 4)
        rng = self.preview(what="bills", when="range", start=(self.today - timedelta(days=230)).isoformat(), end=(self.today - timedelta(days=120)).isoformat())
        self.assertEqual(rng["bills"], 2)  # the 130 and 220 day old bills

    def test_range_is_inclusive_on_both_days(self):
        day = self.days["m4"].isoformat()
        self.assertEqual(self.preview(what="bills", when="range", start=day, end=day)["bills"], 1)

    def test_range_needs_both_dates_in_order(self):
        for extra, message in (({}, "both From and To"), ({"start": "2026-01-02", "end": "2026-01-01"}, "From date must be before To date")):
            response = self.o.post("/api/history/preview/", self.body(when="range", **extra), format="json")
            self.assertEqual(response.status_code, 400)
            self.assertIn(message, response.data["detail"])

    def test_only_what_was_chosen_is_deleted(self):
        response = self.delete(what="bills", when="ever")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["bills"], 4)
        self.assertEqual(Bill.objects.count(), 0)
        self.assertEqual(Purchase.objects.count(), 5)  # purchases untouched
        self.assertTrue(ActivityLog.objects.filter(detail="login new").exists())  # activity untouched

    def test_deleting_the_activity_log_keeps_the_new_history_deleted_line(self):
        self.delete(what="activity", when="ever")
        lines = list(ActivityLog.objects.all())
        self.assertEqual([(a.action, a.warn, a.user_name) for a in lines], [("History deleted", True, "Owner")])
        self.assertEqual(lines[0].detail, "Deleted 4 activity entries (all time)")

    def test_purchases_and_payments_go_but_pending_orders_and_stock_stay(self):
        stock_before = Batch.objects.get(pk=self.batch.pk).qty_left
        response = self.delete(what="purchases", when="ever")
        self.assertEqual(response.data["purchases"], 4)
        self.assertEqual(list(Purchase.objects.values_list("bill_no", flat=True)), ["ORD-1"])  # the pending order is still there
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(PurchaseItem.objects.count(), 1)  # only the pending order's line is left
        self.batch.refresh_from_db()
        self.assertEqual((self.batch.qty_left, self.batch.purchase_id), (stock_before, None))  # stock and batch are not touched

    def test_stock_is_never_changed_by_deleting_everything(self):
        before = list(Batch.objects.values_list("id", "qty_left", "removed"))
        self.delete(what="all", when="ever")
        self.assertEqual(list(Batch.objects.values_list("id", "qty_left", "removed")), before)
        self.assertEqual(Purchase.objects.filter(status="pending").count(), 1)

    def test_bill_numbers_never_restart(self):
        last = max(b.number for b in Bill.objects.all())
        self.delete(what="bills", when="ever")
        self.assertEqual(BillNumberCounter.objects.get(system="Homeopathic").last_number, last)
        self.assertEqual(self.sell("after", self.today).number, last + 1)

    def test_everything_with_a_period_deletes_only_old_rows(self):
        response = self.delete(what="all", when="6")
        self.assertEqual((response.data["bills"], response.data["activity"], response.data["purchases"]), (2, 2, 2))
        self.assertEqual(sorted(Bill.objects.values_list("patient_name", flat=True)), ["m4", "new"])
        self.assertEqual(sorted(Purchase.objects.values_list("bill_no", flat=True)), ["INV-m4", "INV-new", "ORD-1"])

    def test_history_deleted_line_describes_the_deletion(self):
        self.delete(what="bills", when="6")
        line = ActivityLog.objects.get(action="History deleted")
        self.assertEqual(line.detail, "Deleted 2 bills (older than 6 months)")

    def test_nothing_to_delete(self):
        Bill.objects.all().delete()
        response = self.delete(what="bills", when="ever")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Nothing to delete for all time.")
        self.assertFalse(ActivityLog.objects.filter(action="History deleted").exists())

    def test_the_request_must_confirm(self):
        response = self.delete(confirm=False, what="bills", when="ever")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Bill.objects.count(), 4)

    def test_bad_choices(self):
        for body in ({"what": "users", "when": "ever"}, {"what": "bills", "when": "yesterday"}, {"when": "ever"}, {"what": "bills"}):
            response = self.o.post("/api/history/preview/", body, format="json")
            self.assertEqual(response.status_code, 400, body)

    def test_only_the_owner_can_preview_or_delete(self):
        for url in ("/api/history/preview/", "/api/history/delete/"):
            self.assertEqual(APIClient().post(url, self.body(confirm=True), format="json").status_code, 401, url)
            self.assertEqual(self.s.post(url, self.body(confirm=True), format="json").status_code, 403, url)
        self.assertEqual((Bill.objects.count(), Purchase.objects.count()), (4, 5))

    def test_months_ago_handles_month_ends(self):
        self.assertEqual(months_ago(date(2026, 5, 31), 3), date(2026, 2, 28))
        self.assertEqual(months_ago(date(2026, 3, 31), 12), date(2025, 3, 31))
        self.assertEqual(months_ago(date(2024, 2, 29), 12), date(2023, 2, 28))
        self.assertEqual(months_ago(date(2026, 1, 15), 3), date(2025, 10, 15))


class DeleteHistoryKeepsMoneyDueTests(HistorySetup):
    """A dealer bill that is not fully paid is never deleted: that would make what the store owes disappear."""

    def setUp(self):
        super().setUp()
        # HistorySetup's dealer bills are Rs 200 and fully paid. These two still have money due.
        self.unpaid = self.purchase("INV-unpaid", self.days["y2"], status="received", paid="0")
        self.part = self.purchase("INV-part", self.days["m7"], status="received", paid="50")

    def bill_nos(self):
        return sorted(Purchase.objects.values_list("bill_no", flat=True))

    def due(self):
        return reports.dealer_dues()["due"]

    def test_preview_says_how_many_were_kept(self):
        data = self.preview(what="purchases", when="ever")
        self.assertEqual((data["purchases"], data["keptUnpaid"]), (4, 2))
        self.assertEqual(data["keptNote"], "2 dealer bills with money still due were kept.")
        self.assertEqual(data["summary"], "4 dealer purchases")
        self.assertEqual(Purchase.objects.count(), 7)  # a preview deletes nothing

    def test_one_kept_bill_is_worded_in_the_singular(self):
        day = self.days["y2"].isoformat()
        data = self.preview(what="purchases", when="range", start=day, end=day)
        self.assertEqual((data["purchases"], data["keptUnpaid"]), (1, 1))
        self.assertEqual(data["keptNote"], "1 dealer bill with money still due was kept.")

    def test_the_unpaid_and_part_paid_bills_stay_and_so_do_the_dues(self):
        owed = self.due()
        self.assertEqual(owed, 350.0)  # 200 unpaid + 150 still due on the part-paid bill
        response = self.delete(what="purchases", when="ever")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["purchases"], response.data["keptUnpaid"]), (4, 2))
        self.assertEqual(response.data["keptNote"], "2 dealer bills with money still due were kept.")
        self.assertEqual(self.bill_nos(), ["INV-part", "INV-unpaid", "ORD-1"])
        self.assertEqual(self.due(), owed)
        self.assertEqual(list(Payment.objects.values_list("amount", flat=True)), [Decimal("50.00")])  # the part payment stays with its bill
        listed = self.o.get("/api/purchases/").data["purchases"]
        self.assertEqual(sorted(p["billNo"] for p in listed), ["INV-part", "INV-unpaid"])  # still in Dealers & Purchases

    def test_the_history_deleted_line_mentions_the_kept_bills(self):
        self.delete(what="purchases", when="ever")
        line = ActivityLog.objects.get(action="History deleted")
        self.assertEqual(line.detail, "Deleted 4 dealer purchases (all time). 2 dealer bills with money still due were kept.")

    def test_a_period_only_removes_the_paid_bills_inside_it(self):
        response = self.delete(what="all", when="6")  # older than 6 months: the 220 and 500 day old bills
        self.assertEqual((response.data["purchases"], response.data["keptUnpaid"]), (2, 2))
        self.assertEqual(self.bill_nos(), ["INV-m4", "INV-new", "INV-part", "INV-unpaid", "ORD-1"])

    def test_bills_and_activity_are_not_held_back_and_report_nothing_kept(self):
        data = self.preview(what="bills", when="ever")
        self.assertEqual((data["bills"], data["keptUnpaid"], data["keptNote"]), (4, 0, ""))
        response = self.delete(what="bills", when="ever")
        self.assertEqual(response.data["keptNote"], "")
        self.assertEqual(ActivityLog.objects.get(action="History deleted").detail, "Deleted 4 bills (all time)")

    def test_when_only_unpaid_bills_are_left_nothing_is_deleted_and_the_message_says_why(self):
        self.delete(what="purchases", when="ever")
        before = ActivityLog.objects.count()
        answer = self.delete(what="purchases", when="ever")
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(answer.data["detail"], "Nothing to delete for all time. 2 dealer bills with money still due were kept.")
        self.assertEqual(ActivityLog.objects.count(), before)
        preview = self.preview(what="purchases", when="ever")
        self.assertEqual((preview["summary"], preview["keptUnpaid"]), ("", 2))

    def test_a_bill_can_be_deleted_once_it_is_fully_paid(self):
        self.unpaid.record_payment(Decimal("200"), self.today, "Cash", "", self.owner)
        self.part.record_payment(Decimal("149.99"), self.today, "Cash", "", self.owner)
        data = self.preview(what="purchases", when="ever")
        self.assertEqual((data["purchases"], data["keptUnpaid"]), (5, 1))  # one paisa is still due on the part-paid bill
        self.part.record_payment(Decimal("0.01"), self.today, "UPI", "", self.owner)
        self.assertEqual(self.preview(what="purchases", when="ever")["keptUnpaid"], 0)
        self.assertEqual(self.delete(what="purchases", when="ever").data["purchases"], 6)
        self.assertEqual(self.bill_nos(), ["ORD-1"])

    def test_a_bill_with_several_lines_is_judged_on_its_whole_total(self):
        many = self.purchase("INV-many", self.days["y2"], status="received", paid="399.99")
        PurchaseItem.objects.create(purchase=many, medicine=self.arnica, qty=10, buy_price=Decimal("20"))  # 2 lines: Rs 400
        full = self.purchase("INV-full", self.days["y2"], status="received", paid="400")
        PurchaseItem.objects.create(purchase=full, medicine=self.arnica, qty=10, buy_price=Decimal("20"))
        self.delete(what="purchases", when="ever")
        self.assertIn("INV-many", self.bill_nos())
        self.assertNotIn("INV-full", self.bill_nos())

    def test_pending_orders_are_still_never_touched_and_never_counted_as_kept(self):
        data = self.preview(what="all", when="ever")
        self.assertEqual(data["keptUnpaid"], 2)  # the pending order is not one of them
        self.delete(what="all", when="ever")
        self.assertEqual(Purchase.objects.filter(status="pending").count(), 1)

    def test_the_screen_shows_the_kept_note(self):
        js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")
        self.assertIn('"Nothing to delete for "+P.label+(P.keptNote?". "+P.keptNote:"")', js)  # nothing left to delete
        self.assertIn("esc(P.keptNote)", js)  # the confirm box tells which bills stay
        self.assertIn('r.data.keptNote?". "+r.data.keptNote', js)  # the toast after deleting


class SettingsTests(Phase7TestCase):
    def patch(self, body, client=None):
        return (client or self.o).patch("/api/store/", body, format="json")

    def test_everyone_can_read_the_settings(self):
        for client in (self.o, self.s):
            data = client.get("/api/store/").data
            self.assertEqual(data["settings"], {"expiryDays": 30, "billPaper": "A5"})

    def test_only_the_owner_can_change_settings(self):
        for body in ({"theme": "navy"}, {"clinic": {"name": "X"}}, {"settings": {"expiryDays": 10}}):
            self.assertEqual(self.patch(body, self.s).status_code, 403)
            self.assertEqual(self.patch(body, APIClient()).status_code, 401)
        self.assertEqual(StoreSettings.load().theme, "teal")

    def test_store_details_are_saved_and_logged(self):
        response = self.patch({"clinic": {"name": " Demo  Store ", "doctor": "Demo Owner", "phone": "90000 00001", "address": "Main Bazaar"},
                               "settings": {"billPaper": "A4"}})
        self.assertEqual(response.status_code, 200, response.data)
        s = StoreSettings.load()
        self.assertEqual((s.store_name, s.owner_name, s.phone, s.address, s.bill_paper_size), ("Demo Store", "Demo Owner", "90000 00001", "Main Bazaar", "A4"))
        self.assertEqual(response.data["clinic"]["name"], "Demo Store")
        self.assertEqual(list(ActivityLog.objects.values_list("action", flat=True)), ["Store details updated"])

    def test_expiry_days_and_theme_are_logged_separately(self):
        self.patch({"settings": {"expiryDays": 45}})
        self.patch({"theme": "plum"})
        lines = list(ActivityLog.objects.order_by("id").values_list("action", "detail"))
        self.assertEqual(lines, [("Settings changed", "Expiry alert set to 45 days before expiry"), ("Theme changed", "App colours changed to plum")])
        self.assertEqual(self.s.get("/api/store/").data["theme"], "plum")  # it changes for everyone
        self.assertEqual(APIClient().get("/api/public/").data["theme"], "plum")

    def test_saving_the_same_values_logs_nothing(self):
        self.patch({"theme": "teal", "settings": {"expiryDays": 30, "billPaper": "A5"}})
        self.assertEqual(ActivityLog.objects.count(), 0)

    def test_a_part_sent_alone_leaves_the_rest_alone(self):
        self.patch({"clinic": {"name": "Demo Store", "address": "Somewhere"}})
        self.patch({"theme": "black"})
        s = StoreSettings.load()
        self.assertEqual((s.store_name, s.address, s.theme, s.expiry_alert_days), ("Demo Store", "Somewhere", "black", 30))

    def test_validation(self):
        cases = [({"clinic": {"name": ""}}, "store name"), ({"clinic": {}}, "store name"), ({"settings": {"expiryDays": 0}}, "1 and 365"),
                 ({"settings": {"expiryDays": 400}}, "1 and 365"), ({"settings": {"expiryDays": "abc"}}, "1 and 365"),
                 ({"settings": {"billPaper": "A7"}}, "paper size"), ({"theme": "hotpink"}, "app colours")]
        for body, message in cases:
            response = self.patch(body)
            self.assertEqual(response.status_code, 400, body)
            self.assertIn(message, response.data["detail"], body)
        self.assertEqual(ActivityLog.objects.count(), 0)

    def test_all_six_themes_and_five_paper_sizes_work(self):
        for theme in ("teal", "pink", "black", "navy", "plum", "dark"):
            self.assertEqual(self.patch({"theme": theme}).status_code, 200, theme)
        for paper in ("A2", "A3", "A4", "A5", "A6"):
            self.assertEqual(self.patch({"settings": {"billPaper": paper}}).status_code, 200, paper)
