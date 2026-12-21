"""Script tags and HTML typed into any text field.

What these tests prove, and what they do not:
  * API test: text with <script>, event handlers, quotes and template syntax is saved through every free-text field of
    the app and comes back from the API EXACTLY as typed (so nothing is silently half-cleaned), and only as JSON with
    `nosniff` (so a browser can never take an answer for a web page). The screens are therefore the only place where
    the text could turn into code.
  * Code check: static/js/app.js, the only code that draws screens, passes every user-typed field through esc() (or hi(),
    which escapes) before it goes into HTML, the places that take plain text use textContent, and the page itself allows no
    inline script (Content-Security-Policy), so even a missed spot could not run a script.
  * Not proven here: what a real browser draws. For that there is a dev-only script, tools/xss_browser_check.js, which is
    run by hand (see docs/SECURITY.md); it is not part of `manage.py test`.
"""
import io
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from inventory.models import Batch, Dealer, Medicine

PAYLOADS = [
    "<script>alert(1)</script>",
    '"><img src=x onerror=alert(1)>',
    "'><svg/onload=alert(1)>",
    "<b onmouseover=alert(1)>x</b>",
    "</td></tr><script>alert(1)</script>",
    "javascript:alert(1)",
    "{{7*7}} ${7*7} {% load x %}",
    "&lt;script&gt;alert(1)&lt;/script&gt;",
]


def make_user(username, role):
    return User.objects.create_user(username=username, password="Strong#123", name=username.title(), email=f"{username}@example.com",
                                    phone="0000000001", role=role)


class PayloadRoundTripTests(TestCase):
    def setUp(self):
        self.owner = make_user("owner", User.Role.OWNER)
        self.staff = make_user("staff1", User.Role.RECEPTIONIST)
        self.owner_api, self.staff_api = APIClient(), APIClient()
        self.owner_api.force_login(self.owner)
        self.staff_api.force_login(self.staff)
        self.today = timezone.localdate()
        self.dealer = Dealer.objects.create(name="Sample Agency")
        self.med = Medicine.objects.create(name="Arnica 30", company="DemoCo", price=Decimal("10"), default_dealer=self.dealer)
        Batch.objects.create(medicine=self.med, batch_no="A1", qty_left=1000, buy_price=Decimal("5"), dealer=self.dealer,
                             expiry=self.today + timedelta(days=500))
        self.expiry = (self.today + timedelta(days=800)).strftime("%Y-%m")

    def ok(self, answer, what):
        self.assertLess(answer.status_code, 300, f"{what} was refused: {answer.content[:150]!r}")
        self.assert_json_only(answer)
        return answer.json()

    def assert_json_only(self, answer):
        self.assertTrue(answer["Content-Type"].startswith("application/json"), answer["Content-Type"])
        self.assertEqual(answer["X-Content-Type-Options"], "nosniff")

    def test_every_free_text_field_returns_exactly_what_was_typed_and_only_as_json(self):
        seen = []
        for n, payload in enumerate(PAYLOADS):
            tag = f"{payload} #{n}"
            # dealer: name, contact
            dealer = self.ok(self.owner_api.post("/api/dealers/", {"name": tag, "contact": payload, "phone": ""}, format="json"), "dealer")["dealer"]
            # medicine: name, company
            med = self.ok(self.owner_api.post("/api/medicines/", {"name": tag, "company": payload, "system": "Homeopathic",
                                                                  "dealerId": "", "type": "Other", "typeOther": payload[:30].strip(), "price": "10.00", "low": 5},
                                                                 format="json"), "medicine")["medicine"]
            self.assertEqual(med["typeOther"], payload[:30].strip())  # the words typed for the type "Other" come back as typed
            # Stock In: dealer bill no., batch no.
            purchase = self.ok(self.owner_api.post("/api/purchases/", {
                "dealerId": dealer["id"], "billNo": f"{payload} {n}"[:50], "date": self.today.isoformat(), "status": "received", "expected": None,
                "items": [{"medId": med["id"], "qty": 5, "buy": "5.00", "batch": f"{payload}{n}"[:50], "mfg": "", "exp": self.expiry}]},
                format="json"), "stock in")["purchase"]
            # payment reference
            self.ok(self.owner_api.post(f"/api/purchases/{purchase['id']}/payments/", {"amount": "1.00", "date": self.today.isoformat(),
                                                                                       "mode": "Cash", "reference": payload}, format="json"), "payment")
            # bill: patient, address, then the cancel reason
            bill = self.ok(self.staff_api.post("/api/bills/", {"patient": tag, "age": 30, "address": payload, "phone": "",
                                                               "items": [{"medId": str(self.med.pk), "qty": 1}]}, format="json"), "bill")["bill"]
            self.ok(self.staff_api.post(f"/api/bills/{bill['id']}/cancel-request/", {"reason": payload}, format="json"), "cancel request")
            # a new user: name
            self.ok(self.owner_api.post("/api/users/", {"name": tag, "username": f"xss.user{n}", "email": f"xss{n}@example.com", "phone": "0000000002",
                                                        "role": "Receptionist", "temp_password": "Str0ng!Pass#1"}, format="json"), "user")
            seen.append((tag, payload, dealer["id"], med["id"], purchase["id"], bill["id"]))

        # read everything back, as the people who would see it
        dealers = {d["id"]: d for d in self.ok(self.owner_api.get("/api/dealers/"), "dealers list")["dealers"]}
        meds = {m["id"]: m for m in self.ok(self.owner_api.get("/api/medicines/"), "medicines list")["medicines"]}
        bills = {b["id"]: b for b in self.ok(self.owner_api.get("/api/bills/?limit=500"), "bills list")["bills"]}
        purchases = {p["id"]: p for p in self.ok(self.owner_api.get("/api/purchases/"), "purchases list")["purchases"]}
        users = {u["username"]: u for u in self.ok(self.owner_api.get("/api/users/"), "users list")["users"]}
        for n, (tag, payload, dealer_id, med_id, purchase_id, bill_id) in enumerate(seen):
            self.assertEqual(dealers[dealer_id]["name"], tag)
            self.assertEqual(dealers[dealer_id]["contact"], payload)
            self.assertEqual(meds[med_id]["name"], tag)
            self.assertEqual(meds[med_id]["company"], payload)
            self.assertEqual(purchases[purchase_id]["billNo"], f"{payload} {n}"[:50])
            self.assertEqual(purchases[purchase_id]["items"][0]["batch"], f"{payload}{n}"[:50])
            self.assertEqual(purchases[purchase_id]["payments"][0]["ref"], payload)
            self.assertEqual(bills[bill_id]["patient"], tag)
            self.assertEqual(bills[bill_id]["address"], payload)
            self.assertEqual(bills[bill_id]["reason"], payload)
            self.assertEqual(users[f"xss.user{n}"]["name"], tag)
        # the receptionist sees the bills too, and the batches of the stock screens carry the batch numbers
        staff_bills = self.ok(self.staff_api.get("/api/bills/"), "receptionist bills")["bills"]
        self.assertTrue(any(b["patient"] == seen[0][0] for b in staff_bills))
        stock = self.ok(self.staff_api.get("/api/stock/"), "stock")
        self.assertTrue(any(m["name"] == seen[0][0] for m in stock["medicines"]))
        self.assertTrue(any(b["batch"] == f"{PAYLOADS[0]}0"[:50] for b in stock["batches"]))

        # the activity log repeats names inside its sentences
        entries = self.ok(self.owner_api.get("/api/activity/?limit=1000"), "activity log")["entries"]
        details = " | ".join(e["detail"] for e in entries)
        for tag, *_ in seen:
            self.assertIn(tag, details)

    def test_my_own_profile_and_the_store_details_return_exactly_what_was_typed(self):
        for n, payload in enumerate(PAYLOADS):
            me = self.ok(self.owner_api.patch("/api/auth/me/", {"name": payload, "phone": "0000000001", "email": self.owner.email}, format="json"),
                         "profile")["user"]
            self.assertEqual(me["name"], payload)
            self.assertEqual(self.ok(self.owner_api.get("/api/auth/me/"), "me")["user"]["name"], payload)
            store = self.ok(self.owner_api.patch("/api/store/", {"clinic": {"name": payload, "doctor": payload, "phone": "90000 00001", "address": payload, "licence": payload, "footer": payload},
                                                                  "stores": [{"system": s, "name": payload, "phone": "90000 00002", "address": payload, "licence": payload, "footer": payload}
                                                                             for s in ("Ayurvedic", "Allopathic", "Electrohomeopathic")]}, format="json"), "store")
            self.assertEqual((store["clinic"]["name"], store["clinic"]["doctor"], store["clinic"]["address"], store["clinic"]["licence"], store["clinic"]["footer"]), (payload,) * 5)
            for entry in store["stores"]:  # all four stores: name, address, licence number and footer come back exactly as typed
                self.assertEqual((entry["name"], entry["address"], entry["licence"], entry["footer"]), (payload,) * 4, entry["system"])
            # (the GSTIN is not free text: it has a fixed shape, so a payload is refused instead of saved)
            public = self.ok(Client().get("/api/public/"), "public info")
            self.assertEqual(public["storeName"], payload)  # the login page shows this one, with nobody logged in

    def test_an_import_file_with_script_tags_in_every_cell_returns_them_unchanged(self):
        rows = ["name,company,type,price,dealer,batch no,expiry,qty,buy price"]
        for n, payload in enumerate(PAYLOADS):
            cell = payload.replace(",", ";").replace('"', "'")  # keep the CSV simple: no commas or double quotes
            rows.append(f"{cell} import{n},{cell},Tablet,10,,{n}{cell}"[:200] + f",{self.expiry},3,5")
        data = "\n".join(rows).encode()
        preview = self.ok(self.staff_api.post("/api/import/preview/", {"file": SimpleUploadedFile("m.csv", data, content_type="text/csv")}), "import preview")
        self.assertEqual(preview["errs"], [], preview["errs"])
        self.ok(self.staff_api.post("/api/import/commit/", {"file": SimpleUploadedFile("m.csv", data, content_type="text/csv")}), "import commit")
        names = {m["name"] for m in self.ok(self.staff_api.get("/api/medicines/"), "medicines")["medicines"]}
        for n, payload in enumerate(PAYLOADS):
            self.assertIn(f"{payload.replace(',', ';').replace(chr(34), chr(39))} import{n}", names)

    def test_a_refused_request_also_answers_in_json_not_html(self):
        for answer in (self.owner_api.post("/api/dealers/", {"name": PAYLOADS[0] * 20}, format="json"),     # too long
                       self.owner_api.post("/api/medicines/", {"name": PAYLOADS[1]}, format="json"),         # incomplete
                       self.owner_api.get("/api/bills/999999/"), Client().get("/api/bills/")):
            self.assertIn(answer.status_code, (400, 401, 404))
            self.assert_json_only(answer)

    def test_the_page_itself_allows_no_inline_script_so_a_missed_spot_could_not_run_code(self):
        page = Client().get("/")
        html = page.content.decode()
        self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>")
        self.assertNotRegex(html, r"\son[a-z]+\s*=")
        csp = page["Content-Security-Policy"]
        script_src = csp.split("script-src")[1].split(";")[0]
        self.assertEqual(script_src.strip(), "'self'")


class ScreensEscapeEverythingTests(SimpleTestCase):
    """static/js/app.js is the only code that draws the screens."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.js = Path(settings.BASE_DIR, "static/js/app.js").read_text(encoding="utf-8")

    def test_esc_turns_the_five_dangerous_characters_into_entities(self):
        match = re.search(r"const esc=s=>String\(s\?\?\"\"\)\.replace\(/\[(.+?)\]/g,c=>\(\{(.+?)\}\[c\]\)\);", self.js)
        self.assertIsNotNone(match, "esc() changed shape: review it")
        self.assertEqual(set(match.group(1)), set("&<>\"'"))
        for entity in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
            self.assertIn(entity, match.group(2))

    def test_the_helpers_every_screen_uses_escape_what_they_are_given(self):
        for name, must_contain in (("badge", "esc(t)"), ("card", "esc(l)"), ("hi", "esc(t.slice(0,i))"), ("head", "esc(title)")):
            definition = re.search(r"(?:const|function) +" + name + r"\b[^\n]{0,400}", self.js)
            self.assertIsNotNone(definition, name)
            self.assertIn(must_contain, definition.group(0), f"{name}() no longer escapes its text")
        self.assertIn("esc(initials(u.name)", self.js)  # the little round avatar

    def test_the_places_that_take_plain_text_use_textContent_not_innerHTML(self):
        self.assertRegex(self.js, r"function toast\(msg,bad\)\{.*?t\.textContent=msg;")
        self.assertRegex(self.js, r"const mErr=t=>\{const e=\$\(\"#m-err\"\);if\(e\)\{e\.textContent=t;")
        self.assertIn("textContent=S.clinic.name", self.js)  # the store name in the menu bar

    def test_only_the_known_pieces_of_code_assign_html_and_nothing_can_write_a_script_in(self):
        for bad in ("insertAdjacentHTML", "outerHTML", "document.write", "eval(", "new Function", "javascript:", "srcdoc", ".setAttribute(\"on"):
            self.assertNotIn(bad, self.js, bad)
        # innerHTML is assigned in a fixed number of places (print frame, login, main screen, menu, counters, avatar, who, modal)
        self.assertLessEqual(len(re.findall(r"\.innerHTML\s*=", self.js)), 12, "a new innerHTML assignment was added: check it escapes")

    def test_every_user_typed_field_that_goes_into_html_is_escaped(self):
        """Each ${...} that mentions a user-typed field must call esc() or hi() ... unless it is a plain-text message
        (toast, error box) or one of the three reviewed exceptions below."""
        fields = r"(?:name|company|patient|address|phone|batch|billNo|contact|reason|ref|email|username|doctor|detail|file|by|user)"
        mention = re.compile(r"(?<![\w$])(?:[A-Za-z_$][\w$]*(?:\([^()]*\))?\.)+" + fields + r"(?![\w$])|"
                             r"(?<![\w$.])(?:name|username|company|address|phone|reason|ref|email|detail|billNo|contact)(?![\w$(])")
        text_sinks = ("toast(", ".err=", "mErr(")
        reviewed = (  # expression starts that were read and are fine
            'u.name.split(" ").slice(0,2).join(" ")',                   # the greeting: it is the title of head(), which escapes it
            "BH.count>BH.results.length?", "AH.count>AH.results.length?",  # fixed sentences that only contain the word "name"
            'u.role==="Owner"?"You have full access',                  # a fixed sentence that contains the word "username"
        )
        problems, pos = [], 0
        while True:
            pos = self.js.find("${", pos)
            if pos < 0:
                break
            depth, end = 1, pos + 2
            while end < len(self.js) and depth:
                depth += {"{": 1, "}": -1}.get(self.js[end], 0)
                end += 1
            expr = self.js[pos + 2:end - 1].strip()
            before = self.js[max(0, pos - 160):pos]
            tick = before.rfind("`")
            in_text_sink = tick >= 0 and before[:tick].endswith(text_sinks)
            if mention.search(expr) and not re.search(r"(?<![\w$])(esc|hi)\(", expr) and not in_text_sink and not expr.startswith(reviewed):
                problems.append((self.js.count("\n", 0, pos) + 1, expr[:70]))
            pos = end
        self.assertEqual(problems, [], "a user-typed field is put into HTML without esc(): " + str(problems))
