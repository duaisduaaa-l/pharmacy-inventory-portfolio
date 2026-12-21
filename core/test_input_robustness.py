"""Bad input must always get a plain 4xx answer, never a server error (a 500 also e-mails the developer each time)."""
import json
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing.models import Bill
from core.test_ops import make_store
from inventory.models import Batch, Dealer, Medicine, Purchase


def api_routes(patterns=None, prefix=""):
    """Every route that starts with api/, as (route text, view class)."""
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from api_routes(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern) and (prefix + str(p.pattern)).startswith("api/"):
            yield prefix + str(p.pattern), p.callback.view_class


class StoreTestCase(TestCase):
    def setUp(self):
        self.owner, self.staff = make_store()
        self.client_ = APIClient()
        self.client_.force_login(self.owner)
        self.medicine = Medicine.objects.get()
        self.dealer = Dealer.objects.get()
        self.bill = Bill.objects.get()
        self.batch = Batch.objects.get()
        self.purchase = Purchase.objects.create(dealer=self.dealer, bill_no="T-0", bill_date=timezone.localdate(),
                                                status=Purchase.Status.PENDING, expected_date=timezone.localdate())

    def ids(self, route):
        for word, pk in (("users", self.staff.pk), ("medicines", self.medicine.pk), ("batches", self.batch.pk),
                         ("purchases", self.purchase.pk), ("bills", self.bill.pk)):
            route = route.replace(f"{word}/<int:pk>", f"{word}/{pk}")
        return "/" + route


class NoServerErrorForOddInputTests(StoreTestCase):
    BODIES = ["[]", '"text"', "null", "1", "true", "[1, 2, 3]", '{"items": 5}', '{"items": "x"}', '{"items": [null]}',
              '{"items": [[]]}', '{"a": ' * 50 + "1" + "}" * 50, "{}"]

    def test_no_state_changing_route_gives_a_server_error_for_a_body_of_the_wrong_shape(self):
        checked = 0
        for route, view in api_routes():
            for method in ("post", "put", "patch"):
                if not hasattr(view, method):
                    continue
                for body in self.BODIES:
                    answer = getattr(self.client_, method)(self.ids(route), data=body, content_type="application/json")
                    checked += 1
                    self.assertLess(answer.status_code, 500, f"{method.upper()} {route} with body {body[:30]!r}")
                self.client_.force_login(self.owner)  # logout or a password change may have ended the session
        self.assertGreater(checked, 100)

    def test_a_list_instead_of_an_object_is_a_plain_400_on_new_bill(self):
        answer = self.client_.post("/api/bills/", data="[]", content_type="application/json")
        self.assertEqual(answer.status_code, 400)

    def test_garbage_bytes_as_a_body_are_a_400(self):
        answer = self.client_.post("/api/bills/", data=b"\xff\xfe\x00\x01", content_type="application/json")
        self.assertEqual(answer.status_code, 400)


class NullByteInSearchTests(StoreTestCase):
    SEARCH_URLS = ["/api/bills/?q=%00", "/api/bills/summary/?q=%00", "/api/purchases/?q=%00", "/api/purchases/?dealer=%00",
                   "/api/activity/?q=%00", "/api/activity/?user=%00", "/api/activity/?action=%00", "/api/activity/summary/?q=%00",
                   "/api/bills/?status=%00", "/api/bills/?%00=1", "/api/reports/sales/?from=%00"]

    def test_a_nul_character_in_any_search_or_filter_is_a_400_not_a_500(self):
        for url in self.SEARCH_URLS:
            answer = self.client_.get(url)
            self.assertEqual(answer.status_code, 400, url)
            self.assertIn("not allowed", answer.json()["detail"])

    def test_the_same_searches_without_it_still_work(self):
        for url in ("/api/bills/?q=ravi", "/api/bills/summary/?q=ravi", "/api/purchases/?q=T-0", "/api/activity/?q=logged",
                    "/api/activity/summary/", "/api/bills/?status=paid"):
            self.assertEqual(self.client_.get(url).status_code, 200, url)

    def test_a_huge_dealer_number_does_not_crash_the_purchase_list(self):
        self.assertEqual(self.client_.get("/api/purchases/?dealer=" + "9" * 30).status_code, 200)

    def test_a_receptionist_gets_the_same_plain_400(self):
        staff = APIClient()
        staff.force_login(self.staff)
        self.assertEqual(staff.get("/api/bills/?q=%00").status_code, 400)

    def test_anonymous_visitors_get_it_too_before_any_database_work(self):
        self.assertEqual(APIClient().get("/api/bills/?q=%00").status_code, 400)


class OldDatesAreRefusedTests(StoreTestCase):
    def purchase_body(self, bill_date, bill_no="T-1"):
        return {"dealerId": str(self.dealer.pk), "billNo": bill_no, "date": bill_date, "status": "received", "expected": None,
                "items": [{"medId": str(self.medicine.pk), "qty": 5, "buy": "10.00", "batch": "BT1", "mfg": "",
                           "exp": (timezone.localdate() + timedelta(days=800)).strftime("%Y-%m")}]}

    def test_a_dealer_bill_from_the_year_0001_is_refused(self):
        answer = self.client_.post("/api/purchases/", self.purchase_body("0001-01-01"), format="json")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("too far in the past", answer.json()["detail"])

    def test_eleven_years_old_is_refused_and_one_year_old_is_fine(self):
        today = timezone.localdate()
        too_old = (today - timedelta(days=365 * 11)).isoformat()
        self.assertEqual(self.client_.post("/api/purchases/", self.purchase_body(too_old), format="json").status_code, 400)
        fine = (today - timedelta(days=365)).isoformat()
        self.assertEqual(self.client_.post("/api/purchases/", self.purchase_body(fine, "T-2"), format="json").status_code, 201)

    def test_an_old_payment_date_is_refused(self):
        received = Purchase.objects.create(dealer=self.dealer, bill_no="T-9", bill_date=timezone.localdate(),
                                           status=Purchase.Status.RECEIVED)
        answer = self.client_.post(f"/api/purchases/{received.pk}/payments/",
                                   {"amount": "1.00", "date": "0001-01-01", "mode": "Cash", "reference": ""}, format="json")
        self.assertEqual(answer.status_code, 400)

    def test_an_old_date_when_marking_an_order_received_is_refused(self):
        answer = self.client_.post(f"/api/purchases/{self.purchase.pk}/receive/", {"date": "0001-01-01", "items": [{}]}, format="json")
        self.assertEqual(answer.status_code, 400)


class DealerBillLineLimitTests(StoreTestCase):
    def body(self, lines, bill_no):
        exp = (timezone.localdate() + timedelta(days=800)).strftime("%Y-%m")
        return {"dealerId": str(self.dealer.pk), "billNo": bill_no, "date": timezone.localdate().isoformat(), "status": "received",
                "expected": None,
                "items": [{"medId": str(self.medicine.pk), "qty": 1, "buy": "10.00", "batch": f"LN{n}", "mfg": "", "exp": exp}
                          for n in range(lines)]}

    def test_a_bill_with_301_lines_is_refused_with_a_friendly_message_and_saves_nothing(self):
        before = Purchase.objects.count()
        answer = self.client_.post("/api/purchases/", self.body(301, "L-301"), format="json")
        self.assertEqual(answer.status_code, 400)
        self.assertIn("at most 300 medicine lines", answer.json()["detail"])
        self.assertIn("This one has 301", answer.json()["detail"])
        self.assertIn("Split it into two bills", answer.json()["detail"])
        self.assertEqual(Purchase.objects.count(), before)

    def test_a_bill_with_exactly_300_lines_is_saved(self):
        answer = self.client_.post("/api/purchases/", self.body(300, "L-300"), format="json")
        self.assertEqual(answer.status_code, 201, answer.content[:300])
        self.assertEqual(Purchase.objects.get(bill_no="L-300").items.count(), 300)

    def test_a_receptionist_gets_the_same_limit(self):
        staff = APIClient()
        staff.force_login(self.staff)
        self.assertEqual(staff.post("/api/purchases/", self.body(301, "L-302"), format="json").status_code, 400)

    def test_a_pending_order_has_the_same_limit(self):
        body = self.body(301, "L-303")
        body.update(status="pending", expected=timezone.localdate().isoformat())
        self.assertEqual(self.client_.post("/api/purchases/", body, format="json").status_code, 400)


class CsvWithNulByteTests(StoreTestCase):
    def test_a_csv_with_a_nul_byte_is_refused_by_preview_and_by_commit(self):
        data = b"name,company,price\nArnica\x00,DemoCo,10\n"
        for path in ("/api/import/preview/", "/api/import/commit/"):
            answer = self.client_.post(path, {"file": SimpleUploadedFile("m.csv", data, content_type="text/csv")})
            self.assertEqual(answer.status_code, 400, path)
            self.assertIn("cannot be saved", answer.json()["detail"])
        self.assertEqual(Medicine.objects.count(), 1)  # nothing was imported
