"""Tests for bills: FEFO, all-or-nothing save, bill numbers, the cancel flow and role rules."""
import threading
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from core.models import ActivityLog
from inventory.models import Batch, Dealer, Medicine

from . import services
from .models import Bill, BillItemBatch, BillNumberCounter


def make_user(username, role):
    return User.objects.create_user(
        username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
        phone="0000000001", role=role,
    )


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


def make_batch(medicine, batch_no, qty, days, removed=False):
    return Batch.objects.create(
        medicine=medicine, batch_no=batch_no, qty_left=qty, buy_price=Decimal("10"), removed=removed,
        expiry=timezone.localdate() + timedelta(days=days),
    )


class BillTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.o, self.s = client_for(self.owner), client_for(self.staff)
        self.arnica = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50.00"))
        self.nux = Medicine.objects.create(name="Nux Vomica 30", company="DemoCo", price=Decimal("12.50"))

    def body(self, items=None, **change):
        data = {"patient": "Ravi Kumar", "age": 34, "address": "Main Road", "phone": "00000 00001",
                "items": items if items is not None else [{"medId": str(self.arnica.pk), "qty": 2}]}
        data.update(change)
        return data

    def save(self, client=None, **kw):
        return (client or self.s).post("/api/bills/", self.body(**kw), format="json")

    def qty(self, batch):
        batch.refresh_from_db()
        return batch.qty_left


class FefoTests(BillTestCase):
    def test_batch_that_expires_first_goes_out_first(self):
        late = make_batch(self.arnica, "LATE", 10, 300)
        soon = make_batch(self.arnica, "SOON", 10, 60)
        response = self.save(items=[{"medId": str(self.arnica.pk), "qty": 4}])
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((self.qty(soon), self.qty(late)), (6, 10))
        self.assertEqual([a["batch"] for a in response.data["bill"]["items"][0]["alloc"]], ["SOON"])

    def test_one_line_can_span_several_batches(self):
        soon = make_batch(self.arnica, "SOON", 3, 60)
        mid = make_batch(self.arnica, "MID", 4, 120)
        late = make_batch(self.arnica, "LATE", 10, 300)
        response = self.save(items=[{"medId": str(self.arnica.pk), "qty": 9}])
        self.assertEqual(response.status_code, 201)
        self.assertEqual((self.qty(soon), self.qty(mid), self.qty(late)), (0, 0, 8))
        alloc = [(a["batch"], a["qty"]) for a in response.data["bill"]["items"][0]["alloc"]]
        self.assertEqual(alloc, [("SOON", 3), ("MID", 4), ("LATE", 2)])
        links = list(BillItemBatch.objects.order_by("id").values_list("batch__batch_no", "qty"))
        self.assertEqual(links, [("SOON", 3), ("MID", 4), ("LATE", 2)])

    def test_expired_and_removed_batches_are_never_sold(self):
        expired = make_batch(self.arnica, "EXPIRED", 50, -40)
        removed = make_batch(self.arnica, "REMOVED", 50, 200, removed=True)
        good = make_batch(self.arnica, "GOOD", 5, 200)
        ok = self.save(items=[{"medId": str(self.arnica.pk), "qty": 5}])
        self.assertEqual(ok.status_code, 201)
        too_many = self.save(items=[{"medId": str(self.arnica.pk), "qty": 1}])
        self.assertEqual(too_many.status_code, 400)  # only expired / removed stock is left
        self.assertEqual((self.qty(expired), self.qty(removed), self.qty(good)), (50, 50, 0))

    def test_batch_that_expires_today_can_still_be_sold(self):
        today_batch = Batch.objects.create(medicine=self.arnica, batch_no="T", qty_left=1, buy_price=1, expiry=timezone.localdate())
        # expiry is stored as the month end, so make sure it is today or later
        self.assertGreaterEqual(today_batch.expiry, timezone.localdate())
        self.assertEqual(self.save(items=[{"medId": str(self.arnica.pk), "qty": 1}]).status_code, 201)


class SaveBillTests(BillTestCase):
    def setUp(self):
        super().setUp()
        self.b1 = make_batch(self.arnica, "A1", 10, 100)
        self.n1 = make_batch(self.nux, "N1", 3, 100)

    def test_bill_is_saved_with_snapshot_total_and_log(self):
        response = self.save(items=[{"medId": str(self.arnica.pk), "qty": 2, "price": 50}, {"medId": str(self.nux.pk), "qty": 3, "price": "12.50"}])
        self.assertEqual(response.status_code, 201, response.data)
        bill = Bill.objects.get()
        self.assertEqual((bill.number, bill.total, bill.status), (1001, Decimal("137.50"), "paid"))
        self.assertEqual((bill.patient_name, bill.patient_age, bill.patient_address, bill.patient_phone), ("Ravi Kumar", 34, "Main Road", "0000000001"))
        self.assertEqual((bill.created_by, bill.created_by_name), (self.staff, "Staff1"))
        item = bill.items.first()
        self.assertEqual((item.medicine_name, item.company, item.price, item.qty), ("Arnica 30", "DemoCo", Decimal("50.00"), 2))
        self.assertEqual((self.qty(self.b1), self.qty(self.n1)), (8, 0))
        data = response.data["bill"]
        self.assertEqual((data["no"], data["total"], data["status"], data["by"], data["age"]), (1001, 137.5, "paid", "Staff1", "34"))
        self.assertEqual({b["batch"]: b["qty"] for b in response.data["batches"]}, {"A1": 8, "N1": 0})
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.action, entry.detail), ("Bill created", "Homeopathic #1001 for Ravi Kumar, 2 medicines, ₹137.50"))

    def test_old_bill_keeps_its_price_and_name_after_the_medicine_changes(self):
        self.save()
        self.arnica.price, self.arnica.name = Decimal("80"), "Arnica Montana 30"
        self.arnica.save()
        item = self.o.get(f"/api/bills/{Bill.objects.get().pk}/").data["bill"]["items"][0]
        self.assertEqual((item["name"], item["price"]), ("Arnica 30", 50.0))

    def test_only_patient_name_is_required(self):
        response = self.save(age="", address="", phone="")
        self.assertEqual(response.status_code, 201, response.data)
        bill = Bill.objects.get()
        self.assertEqual((bill.patient_age, bill.patient_address, bill.patient_phone), (None, "", ""))

    def test_validation_messages(self):
        arnica = str(self.arnica.pk)
        cases = [
            ({"patient": ""}, "patient's name"), ({"patient": "   "}, "patient's name"),
            ({"age": 121}, "0 to 120"), ({"age": -1}, "0 to 120"), ({"age": "abc"}, "0 to 120"),
            ({"phone": "12345"}, "10-digit"), ({"items": []}, "at least one medicine"),
            ({"items": [{"medId": arnica, "qty": 0}]}, "1 or more"), ({"items": [{"medId": arnica, "qty": "1.5"}]}, "whole number"),
            ({"items": [{"medId": "9999", "qty": 1}]}, "Pick a medicine"),
            ({"items": [{"medId": arnica, "qty": 1}, {"medId": arnica, "qty": 2}]}, "twice"),
        ]
        for change, message in cases:
            response = self.save(**change)
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(message, response.data["detail"], change)
        self.assertEqual((Bill.objects.count(), self.qty(self.b1)), (0, 10))

    def test_not_enough_stock_saves_nothing(self):
        response = self.save(items=[{"medId": str(self.arnica.pk), "qty": 2}, {"medId": str(self.nux.pk), "qty": 4}])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Not enough stock for Nux Vomica 30 now. Only 3 left.")
        # all-or-nothing: the first line was not taken either, no bill, no log
        self.assertEqual((self.qty(self.b1), self.qty(self.n1), Bill.objects.count(), ActivityLog.objects.count()), (10, 3, 0, 0))

    def test_failed_save_does_not_use_up_a_bill_number(self):
        self.save(items=[{"medId": str(self.nux.pk), "qty": 99}])
        self.assertEqual(self.save().data["bill"]["no"], 1001)

    def test_price_changed_since_the_screen_loaded_is_refused(self):
        response = self.save(items=[{"medId": str(self.arnica.pk), "qty": 1, "price": "45.00"}])
        self.assertEqual(response.status_code, 400)
        self.assertIn("price of Arnica 30 changed to ₹50.00", response.data["detail"])
        self.assertEqual(Bill.objects.count(), 0)

    def test_deleted_medicine_cannot_be_billed(self):
        self.nux.is_active = False
        self.nux.save()
        response = self.save(items=[{"medId": str(self.nux.pk), "qty": 1}])
        self.assertEqual(response.status_code, 400)
        self.assertIn("no longer in the medicine list", response.data["detail"])

    def test_there_is_no_way_to_edit_or_delete_a_bill(self):
        bill_id = self.save().data["bill"]["id"]
        for method in ("put", "patch", "delete"):
            self.assertEqual(getattr(self.o, method)(f"/api/bills/{bill_id}/", {}, format="json").status_code, 405, method)
        self.assertEqual(Bill.objects.count(), 1)


class BillNumberTests(BillTestCase):
    def setUp(self):
        super().setUp()
        make_batch(self.arnica, "A1", 100, 100)

    def test_numbers_go_up_from_1001(self):
        self.assertEqual([self.save().data["bill"]["no"] for _ in range(3)], [1001, 1002, 1003])

    def test_numbers_never_repeat_after_history_is_deleted(self):
        self.save()
        self.save()
        Bill.objects.all().delete()  # what "Delete history" does
        self.assertEqual(self.save().data["bill"]["no"], 1003)


class BillAccessTests(BillTestCase):
    def setUp(self):
        super().setUp()
        make_batch(self.arnica, "A1", 100, 100)
        self.today_bill = Bill.objects.get(pk=self.save().data["bill"]["id"])
        self.old_bill = Bill.objects.get(pk=self.save(patient="Old Patient").data["bill"]["id"])
        Bill.objects.filter(pk=self.old_bill.pk).update(created_at=timezone.now() - timedelta(days=3))

    def test_not_logged_in_gets_401(self):
        b = self.today_bill.pk
        for method, url in (("get", "/api/bills/"), ("post", "/api/bills/"), ("get", f"/api/bills/{b}/"),
                            ("post", f"/api/bills/{b}/cancel-request/"), ("post", f"/api/bills/{b}/cancel/"), ("post", f"/api/bills/{b}/keep/")):
            self.assertEqual(getattr(APIClient(), method)(url, {}, format="json").status_code, 401, url)

    def test_receptionist_gets_403_on_owner_actions(self):
        for action in ("cancel", "keep"):
            response = self.s.post(f"/api/bills/{self.today_bill.pk}/{action}/", {"reason": "x"}, format="json")
            self.assertEqual(response.status_code, 403, action)
        self.today_bill.refresh_from_db()
        self.assertEqual(self.today_bill.status, "paid")

    def test_owner_sees_all_bills_receptionist_only_todays(self):
        self.assertEqual(len(self.o.get("/api/bills/").data["bills"]), 2)
        mine = self.s.get("/api/bills/").data["bills"]
        self.assertEqual([b["patient"] for b in mine], ["Ravi Kumar"])
        self.assertEqual(self.s.get(f"/api/bills/{self.old_bill.pk}/").status_code, 404)
        self.assertEqual(self.s.get(f"/api/bills/{self.today_bill.pk}/").status_code, 200)
        self.assertEqual(self.o.get(f"/api/bills/{self.old_bill.pk}/").status_code, 200)

    def test_receptionist_cannot_request_cancel_of_an_older_bill(self):
        response = self.s.post(f"/api/bills/{self.old_bill.pk}/cancel-request/", {"reason": "Wrong medicine"}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_owner_can_filter_by_date(self):
        today = timezone.localdate().isoformat()
        self.assertEqual(len(self.o.get(f"/api/bills/?from={today}").data["bills"]), 1)
        self.assertEqual(len(self.o.get(f"/api/bills/?to={(timezone.localdate() - timedelta(days=1)).isoformat()}").data["bills"]), 1)

    def test_user_who_must_set_a_password_is_blocked(self):
        self.staff.must_change_password = True
        self.staff.save()
        self.assertEqual(client_for(self.staff).get("/api/bills/").status_code, 403)

    def test_bill_list_does_not_run_a_query_per_bill(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def queries_for_list():
            with CaptureQueriesContext(connection) as captured:
                self.o.get("/api/bills/")
            return len(captured)

        with_two_bills = queries_for_list()
        for _ in range(8):
            self.save()
        self.assertEqual(queries_for_list(), with_two_bills)  # 10 bills cost the same number of queries as 2


class CancelFlowTests(BillTestCase):
    def setUp(self):
        super().setUp()
        self.soon = make_batch(self.arnica, "SOON", 3, 60)
        self.late = make_batch(self.arnica, "LATE", 10, 300)
        self.other = make_batch(self.nux, "N1", 5, 100)
        response = self.save(items=[{"medId": str(self.arnica.pk), "qty": 5}, {"medId": str(self.nux.pk), "qty": 1}])
        self.bill = Bill.objects.get(pk=response.data["bill"]["id"])
        self.url = f"/api/bills/{self.bill.pk}/"
        ActivityLog.objects.all().delete()

    def stock(self):
        return (self.qty(self.soon), self.qty(self.late), self.qty(self.other))

    def test_receptionist_sends_a_request_with_a_reason(self):
        self.assertEqual(self.stock(), (0, 8, 4))
        no_reason = self.s.post(self.url + "cancel-request/", {"reason": " "}, format="json")
        self.assertEqual(no_reason.status_code, 400)
        response = self.s.post(self.url + "cancel-request/", {"reason": "Wrong medicine given"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data["bill"]["status"], response.data["bill"]["reason"]), ("cancel_req", "Wrong medicine given"))
        self.assertEqual(self.stock(), (0, 8, 4))  # a request does not touch stock
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.action, entry.warn), ("Cancel request", True))
        self.assertIn("Homeopathic #1001", entry.detail)
        again = self.s.post(self.url + "cancel-request/", {"reason": "Again"}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_owner_says_yes_and_every_unit_goes_back_to_its_own_batch(self):
        self.s.post(self.url + "cancel-request/", {"reason": "Wrong medicine given"}, format="json")
        response = self.o.post(self.url + "cancel/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.stock(), (3, 10, 5))  # exactly as before the bill
        self.bill.refresh_from_db()
        self.assertEqual((self.bill.status, self.bill.cancel_reason), ("cancelled", "Wrong medicine given"))
        self.assertEqual({b["batch"]: b["qty"] for b in response.data["batches"]}, {"SOON": 3, "LATE": 10, "N1": 5})
        entry = ActivityLog.objects.get(action="Bill cancelled")
        self.assertTrue(entry.warn)

    def test_owner_says_no_and_the_bill_stays_paid(self):
        self.s.post(self.url + "cancel-request/", {"reason": "Wrong medicine given"}, format="json")
        response = self.o.post(self.url + "keep/", format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data["bill"]["status"], response.data["bill"]["reason"]), ("paid", ""))
        self.assertEqual(self.stock(), (0, 8, 4))
        self.assertTrue(ActivityLog.objects.filter(action="Cancel rejected").exists())
        self.assertEqual(self.o.post(self.url + "keep/", format="json").status_code, 400)  # nothing waiting now

    def test_owner_cancels_directly_but_needs_a_reason(self):
        self.assertEqual(self.o.post(self.url + "cancel/", {}, format="json").status_code, 400)
        response = self.o.post(self.url + "cancel/", {"reason": "Patient returned medicine"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.stock(), (3, 10, 5))
        self.assertEqual(response.data["bill"]["reason"], "Patient returned medicine")

    def test_cancelling_twice_does_not_return_stock_twice(self):
        self.o.post(self.url + "cancel/", {"reason": "Mistake"}, format="json")
        again = self.o.post(self.url + "cancel/", {"reason": "Mistake"}, format="json")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(self.stock(), (3, 10, 5))
        self.assertEqual(self.s.post(self.url + "cancel-request/", {"reason": "x"}, format="json").status_code, 400)

    def test_stock_goes_back_even_if_the_batch_has_expired_since(self):
        Batch.objects.filter(pk=self.soon.pk).update(expiry=timezone.localdate() - timedelta(days=40))
        self.o.post(self.url + "cancel/", {"reason": "Mistake"}, format="json")
        self.assertEqual(self.qty(self.soon), 3)  # same batch, even though it cannot be sold any more

    def test_cancelled_bill_keeps_its_number_and_stays_in_the_list(self):
        self.o.post(self.url + "cancel/", {"reason": "Mistake"}, format="json")
        bills = self.o.get("/api/bills/").data["bills"]
        self.assertEqual([(b["no"], b["status"]) for b in bills], [(1001, "cancelled")])
        self.assertEqual(self.save(items=[{"medId": str(self.nux.pk), "qty": 1}]).data["bill"]["no"], 1002)


class TwoSavesAtOnceTests(TransactionTestCase):
    """Two people press Save Bill at the same moment for the LAST unit: only one bill may be saved."""

    def setUp(self):
        cache.clear()
        self.users = [make_user("staff1", User.Role.RECEPTIONIST), make_user("staff2", User.Role.RECEPTIONIST)]
        self.medicine = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("50"))
        self.batch = make_batch(self.medicine, "LAST", 1, 100)

    def test_only_one_of_two_simultaneous_bills_gets_the_last_unit(self):
        barrier = threading.Barrier(2)
        results = []

        def save_bill(user):
            try:
                barrier.wait(timeout=10)
                data = {"patient": f"Patient of {user.name}", "age": None, "address": "", "phone": "",
                        "items": [{"medId": self.medicine, "qty": 1, "price": None}]}
                results.append(("saved", services.create_bills(user, data)[0].number))
            except ValidationError as error:
                results.append(("refused", error.messages[0]))
            except Exception as error:  # anything else is a real bug
                results.append(("error", repr(error)))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=save_bill, args=(user,)) for user in self.users]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(sorted(kind for kind, _ in results), ["refused", "saved"], results)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.qty_left, 0)  # never negative, never sold twice
        self.assertEqual(Bill.objects.count(), 1)
        self.assertEqual(Bill.objects.get().number, 1001)
        self.assertEqual(BillNumberCounter.objects.get(system="Homeopathic").last_number, 1001)  # the refused save used no number
        refused = next(message for kind, message in results if kind == "refused")
        self.assertIn("Not enough stock for Arnica 30 now", refused)
