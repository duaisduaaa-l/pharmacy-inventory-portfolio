"""Fill the PUBLIC DEMO site with realistic FAKE data.  Usage:

    python manage.py seed_demo            fill an empty database
    python manage.py seed_demo --reset    wipe the demo data first (run this every night on the demo site)

It only runs when DEMO_MODE is on (and DEMO_MODE needs a second confirmation setting, see config/demo_guard.py).
Everything here is made up: no real store, owner, patient or dealer. Safe to show to anyone.
"""
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction
from django.utils import timezone

from accounts.models import PasswordResetOTP, User
from billing import services as billing
from billing.models import Bill, BillNumberCounter
from core.activity import log_activity
from core.demo import DEMO_ACCOUNTS, DEMO_USER_PREFIX
from core.models import ActivityLog, StoreProfile, StoreSettings
from core.utils import end_of_month
from inventory import services as stock
from inventory.models import Batch, Dealer, Medicine, Purchase

# (name, company, type, price, low stock limit, dealer number)
MEDICINES = [
    ("Arnica Montana 30C", "DemoCo", "Drops", 95, 10, 0), ("Arnica Montana 200C", "DemoCo", "Drops", 120, 8, 0),
    ("Belladonna 30C", "Example Labs", "Drops", 110, 10, 1), ("Nux Vomica 30C", "DemoCo", "Drops", 90, 10, 0),
    ("Pulsatilla 200C", "Sample Labs", "Drops", 140, 6, 1), ("Calendula Ointment 25g", "DemoCo", "Gel", 70, 8, 2),
    ("Calendula Mother Tincture", "Example Labs", "Drops", 160, 5, 1), ("Rhus Tox 30C", "DemoCo", "Drops", 90, 10, 0),
    ("Bryonia Alba 30C", "Sample Labs", "Drops", 100, 8, 1), ("Sulphur 30C", "DemoCo", "Drops", 85, 10, 0),
    ("Lycopodium 200C", "Example Labs", "Drops", 135, 6, 1), ("Phosphorus 30C", "DemoCo", "Drops", 95, 8, 0),
    ("Ignatia Amara 30C", "Sample Labs", "Drops", 105, 8, 1), ("Arsenicum Album 30C", "DemoCo", "Drops", 90, 10, 0),
    ("Bio-Combination No. 12", "DemoCo", "Tablet", 85, 15, 2), ("Bio-Combination No. 18", "DemoCo", "Tablet", 85, 15, 2),
    ("Alfalfa Tonic 450ml", "Example Labs", "Syrup", 210, 6, 1), ("Homeopathic Cough Syrup 100ml", "Trial Pharma", "Syrup", 120, 8, 2),
    ("Calcarea Phosphorica 6X", "Sample Labs", "Tablet", 75, 12, 1), ("Hepar Sulph 30C", "DemoCo", "Drops", 95, 8, 0),
]
# Ayurvedic, Allopathic and Electrohomeopathic medicines, so the demo shows all four stores. Everything not listed here is Homeopathic.
OTHER_SYSTEMS = [
    ("Ashwagandha Tablets 60", "Sample Herbals", "Ayurvedic", "Tablet", 180, 10, 2),
    ("Triphala Churna 100g", "Demo Ayur Labs", "Ayurvedic", "Other", 90, 8, 2),
    ("Chyawanprash 500g", "Sample Herbals", "Ayurvedic", "Other", 245, 6, 2),
    ("Tulsi Drops 30ml", "Demo Ayur Labs", "Ayurvedic", "Drops", 95, 8, 2),
    ("Paracetamol 500mg Strip", "Demo Pharma Co", "Allopathic", "Tablet", 30, 30, 1),
    ("Amoxicillin 500mg Capsules", "Demo Pharma Co", "Allopathic", "Capsule", 95, 20, 1),
    ("Cetirizine 10mg Strip", "Test Remedies", "Allopathic", "Tablet", 40, 20, 1),
    ("ORS Sachet", "Test Remedies", "Allopathic", "Sachet", 22, 25, 0),
    ("Electro Homeopathy Red Spagyric 30ml", "Demo Electro Labs", "Electrohomeopathic", "Drops", 150, 6, 1),
    ("Electro Homeopathy White Spagyric 30ml", "Demo Electro Labs", "Electrohomeopathic", "Drops", 150, 6, 1),
    ("Electro Homeopathy Blue Spagyric 30ml", "Demo Electro Labs", "Electrohomeopathic", "Drops", 150, 6, 1),
]
SYSTEM_OF = {name: system for name, _c, system, *_rest in OTHER_SYSTEMS}
MEDICINES += [(n, c, t, p, low, d) for n, c, _s, t, p, low, d in OTHER_SYSTEMS]
DEALERS = [("Sample Pharma Agency", "Rakesh Verma", "9000000011"), ("Demo Homeo Distributors", "Anil Kapoor", "9000000012"),
           ("Test Medicos", "Seema Arora", "9000000013")]
PATIENTS = ["Gurpreet Kaur", "Ramesh Kumar", "Sunita Devi", "Aman Verma", "Jaspreet Singh", "Pooja Rani", "Vikas Sharma",
            "Neha Bansal", "Harjit Singh", "Kiran Bala", "Manpreet Kaur", "Sandeep Kumar", "Rekha Sharma", "Amit Gupta",
            "Sneha Arora", "Balwinder Singh", "Anita Devi", "Rohit Mehra", "Pinky Rani", "Davinder Singh"]


def at(day, hour, minute=0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def set_log_time(entry, moment):
    """Move a log line to a past moment. The log refuses normal edits (nobody can edit it), so this goes
    around that on purpose. It is used ONLY here, to make fake history look like it happened over months."""
    models.QuerySet.update(ActivityLog.objects.filter(pk=entry.pk), time=moment)


class Command(BaseCommand):
    help = "Fill the public demo site with fake data (only when DEMO_MODE is on)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete all existing data first, then fill it again.")

    def handle(self, *args, **options):
        if not settings.DEMO_MODE:
            raise CommandError("seed_demo only runs on the public demo site (DEMO_MODE is off here). Nothing was changed.")
        if options["reset"]:
            self.wipe()
        elif Medicine.objects.exists() or Bill.objects.exists() or User.objects.exists():
            raise CommandError("The database already has data. Use --reset to replace it with fresh demo data.")
        self.rng = random.Random(42)  # the same fake data every time
        self.today = timezone.localdate()
        with transaction.atomic():
            self.seed()
        self.stdout.write(self.style.SUCCESS(
            f"Demo data ready: {Bill.objects.count()} bills, {Medicine.objects.count()} medicines, "
            f"{Purchase.objects.count()} dealer bills, {ActivityLog.objects.count()} activity lines."))

    # ------------------------------------------------------------------ wipe
    def wipe(self):
        """Delete everything so the demo starts fresh. Refuses if a real (non-demo) user exists.
        Users that visitors added on the demo site have the demo prefix too, so they are wiped with the rest."""
        strangers = User.objects.exclude(username__startswith=DEMO_USER_PREFIX)
        if strangers.exists():
            raise CommandError("This database has users that are not demo users. Refusing to wipe it. "
                               "(Is DEMO_MODE switched on by mistake on the real store?)")
        with transaction.atomic():
            Bill.objects.all().delete()
            Purchase.objects.all().delete()
            Batch.objects.all().delete()
            Medicine.objects.all().delete()
            Dealer.objects.all().delete()
            ActivityLog.objects.all().delete()
            PasswordResetOTP.objects.all().delete()
            User.objects.all().delete()
            Session.objects.all().delete()
            StoreSettings.objects.all().delete()
            StoreProfile.objects.all().delete()
            BillNumberCounter.objects.all().delete()  # bill numbers start again from 1001 in the demo
        cache.clear()  # login lockouts

    # ------------------------------------------------------------------ the fake store
    def seed(self):
        today, rng = self.today, self.rng
        s = StoreSettings.load()
        s.store_name, s.owner_name, s.phone = "Demo Homeopathic Store", "Demo Owner", "90000 00000"
        s.licence_no = "DEMO-LIC-H-0001"  # made up, like everything else here
        s.footer = "Get well soon. Demo footer line."
        s.address, s.expiry_alert_days, s.bill_paper_size, s.theme = "Demo Street, Demo City", 30, "A5", "teal"
        s.save()
        # Every store has its own details (nothing is borrowed from another store). All made up. The Pharmacy has a GSTIN, the others none.
        for system, name, licence, phone, address, gstin in (
                ("Ayurvedic", "Demo Ayurvedic Store", "DEMO-LIC-A-0002", "90000 00002", "Demo Herb Lane, Demo City", ""),
                ("Allopathic", "Demo Pharmacy", "DEMO-LIC-P-0003", "90000 00003", "Demo Market Road, Demo City", "00AAAAA0000A1Z0"),
                ("Electrohomeopathic", "Demo Electro Store", "DEMO-LIC-E-0004", "", "Demo Electro Lane, Demo City", "")):
            StoreProfile.objects.update_or_create(system=system, defaults={
                "name": name, "licence_no": licence, "phone": phone, "address": address, "gstin": gstin})

        accounts = DEMO_ACCOUNTS
        self.owner = User.objects.create_user(
            username=accounts["owner"]["username"], password=accounts["owner"]["password"], name=accounts["owner"]["name"],
            email="demo.owner@example.com", phone="9000000001", role=User.Role.OWNER)
        self.staff = User.objects.create_user(
            username=accounts["receptionist"]["username"], password=accounts["receptionist"]["password"],
            name=accounts["receptionist"]["name"], email="demo.staff@example.com", phone="9000000002", role=User.Role.RECEPTIONIST)
        User.objects.create_user(username="demo.former", password="Demo@12345", name="Demo Former Staff",
                                 email="demo.former@example.com", phone="9000000003", role=User.Role.RECEPTIONIST, is_active=False)
        User.objects.filter(pk__in=[self.owner.pk, self.staff.pk]).update(last_login=timezone.now())
        entry = log_activity(self.owner, ActivityLog.Action.USER_ADDED, "Demo Receptionist added as Receptionist (username demo.staff)")
        set_log_time(entry, at(today - timedelta(days=125), 10))

        self.dealers = [Dealer.objects.create(name=n, contact_person=c, phone=p) for n, c, p in DEALERS]
        self.meds = [Medicine.objects.create(name=n, company=c, type=t, price=Decimal(p), low_stock_limit=low,
                                             system=SYSTEM_OF.get(n, "Homeopathic"), default_dealer=self.dealers[d])
                     for n, c, t, p, low, d in MEDICINES]
        self.by_system = {s: [m for m in self.meds if m.system == s] for s in ("Homeopathic", "Ayurvedic", "Allopathic", "Electrohomeopathic")}
        for m in self.meds[:3]:
            set_log_time(log_activity(self.owner, ActivityLog.Action.MEDICINE_ADDED, f"{m.name} added to medicine list"), at(today - timedelta(days=126), 11))

        self.stock_in_history()
        self.bills_over_the_months()
        self.pending_orders_and_payments()
        self.shop_states()
        self.sprinkle_history()

    def purchase(self, dealer_no, bill_no, days_ago, lines, status="received", expected=None, user=None):
        """A dealer bill made through the real Stock In service, so batches and the log are real."""
        day = self.today - timedelta(days=days_ago)
        items = [{"medId": m, "qty": q, "buy": (m.price * Decimal("0.65")).quantize(Decimal("0.01")), "batch": batch,
                  "mfg": (day - timedelta(days=120)) if status == "received" else None, "exp": exp if status == "received" else None}
                 for m, q, batch, exp in lines]
        p = stock.create_purchase(user or self.staff, {"dealerId": self.dealers[dealer_no], "billNo": bill_no, "date": day,
                                                       "status": status, "expected": expected, "items": items})
        entry = ActivityLog.objects.latest("id")
        set_log_time(entry, at(day, 12))
        return p

    def stock_in_history(self):
        """Opening stock: three big dealer bills about four months ago (plenty, so the fake bills never run out)."""
        today = self.today
        long = today + timedelta(days=520)
        for dealer_no in range(3):
            lines = [(m, 260, f"{m.name[:3].upper()}{dealer_no}A", long) for m, row in zip(self.meds, MEDICINES) if row[5] == dealer_no]
            self.purchase(dealer_no, f"SPA-{100 + dealer_no}", 130, lines, user=self.owner)
        # A second, earlier-expiry batch of a few medicines, so first-expiry-first-out is easy to see
        early = [(self.meds[0], 80, "ARN-EARLY", today + timedelta(days=75)), (self.meds[3], 60, "NUX-EARLY", today + timedelta(days=95))]
        self.purchase(0, "SPA-210", 70, early)

    def bills_over_the_months(self):
        """About four months of fake bills, oldest first, so bill numbers go up with time."""
        rng, today = self.rng, self.today
        cancel_candidate = None
        for days_ago in range(120, -1, -1):
            day = today - timedelta(days=days_ago)
            count = 4 if days_ago == 0 else (rng.randint(0, 2) if day.weekday() == 6 else rng.randint(2, 6))
            # the day's bills in time order (never later than "now"), so bill numbers go up with time
            moments = sorted(min(at(day, rng.randint(9, 19), rng.randint(0, 59)), timezone.now() - timedelta(minutes=1))
                             for _ in range(count))
            for k in range(count):
                maker = self.staff if rng.random() < 0.85 else self.owner
                # most carts are Homeopathic; some are Ayurvedic or Allopathic, and every 40th mixes two systems
                # (so it is split into two bills, one per system)
                roll = rng.random()
                pool = self.by_system["Homeopathic" if roll < 0.74 else "Ayurvedic" if roll < 0.84 else "Allopathic" if roll < 0.93 else "Electrohomeopathic"]
                picked = rng.sample(pool, rng.randint(1, 3))
                if rng.randint(1, 40) == 1:
                    picked = picked[:2] + [rng.choice(self.by_system["Allopathic"])]
                lines = [{"medId": m, "qty": rng.randint(1, 2 if m.type != "Tablet" else 3), "price": None} for m in picked]
                made = billing.create_bills(maker, {"patient": rng.choice(PATIENTS), "age": rng.choice([None, 7, 24, 35, 52, 64]),
                                                    "address": "", "phone": "", "items": lines})
                bill, moment = made[0], moments[k]
                Bill.objects.filter(pk__in=[b.pk for b in made]).update(created_at=moment)
                for entry in ActivityLog.objects.order_by("-id")[:len(made)]:
                    set_log_time(entry, moment)
                if days_ago == 12 and k == 0:
                    cancel_candidate = bill
                if days_ago == 0 and k == count - 1:
                    request_for = bill
        # one cancelled bill (the Owner agreed) and one cancel request waiting for the Owner today
        billing.cancel_bill(self.owner, cancel_candidate.pk, "Patient returned the medicine")
        set_log_time(ActivityLog.objects.latest("id"), at(today - timedelta(days=11), 10))
        billing.request_cancel(self.staff, request_for.pk, "Wrong medicine given")

    def pending_orders_and_payments(self):
        today = self.today
        order_lines = [(self.meds[4], 40, "", None), (self.meds[12], 30, "", None)]
        for no, (dealer_no, days_ago, expected_in) in enumerate([(1, 9, -3), (2, 3, 0), (0, 1, 5)], start=1):
            self.purchase(dealer_no, f"DEMO-ORD-{no}", days_ago, order_lines[:1 + no % 2], status="pending",
                          expected=today + timedelta(days=expected_in))
        # a recent delivery, then dealer payments: one paid, one part paid, the rest unpaid
        recent = [(self.meds[1], 40, "ARN2X", today + timedelta(days=700)), (self.meds[7], 50, "RHU2X", today + timedelta(days=640))]
        self.purchase(0, "SPA-305", 12, recent)
        for bill_no, days_ago, share in (("SPA-100", 120, 1), ("SPA-210", 60, Decimal("0.5")), ("SPA-305", 5, 0)):
            p = Purchase.objects.get(bill_no=bill_no)
            amount = (p.total * Decimal(share)).quantize(Decimal("0.01"))
            if amount > 0:
                p.record_payment(amount, today - timedelta(days=days_ago), "UPI", "", self.owner)
                set_log_time(ActivityLog.objects.latest("id"), at(today - timedelta(days=days_ago), 15))

    def shop_states(self):
        """Make the alerts screen interesting: expired, near expiry, low stock and stock out."""
        today, meds = self.today, self.meds
        # Expired stock still on the shelf
        Batch.objects.create(medicine=meds[9], batch_no="SUL-OLD", expiry=today - timedelta(days=45), qty_left=12,
                             buy_price=Decimal("55.00"), dealer=self.dealers[0])
        # Near expiry (expiry is always a month end; the end of this month is at most 30 days away)
        Batch.objects.create(medicine=meds[7], batch_no="RHU-NEAR", expiry=end_of_month(today), qty_left=30,
                             buy_price=Decimal("58.00"), dealer=self.dealers[0])
        # Low stock (below its limit) and stock out
        Batch.objects.filter(medicine=meds[4]).update(qty_left=3)   # Pulsatilla 200C, limit 6
        Batch.objects.filter(medicine=meds[12]).update(qty_left=0)  # Ignatia Amara 30C
        # An expired batch that was already taken off the shelf
        Batch.objects.create(medicine=meds[16], batch_no="ALF-GONE", expiry=today - timedelta(days=100), qty_left=5,
                             buy_price=Decimal("120.00"), dealer=self.dealers[1], removed=True)

    def sprinkle_history(self):
        """Logins, logouts and a few other lines so the Activity Log looks lived in."""
        today = self.today
        for days_ago in range(60, 0, -1):
            day = today - timedelta(days=days_ago)
            if day.weekday() == 6:
                continue
            set_log_time(log_activity(self.staff, ActivityLog.Action.LOGGED_IN, "Logged in"), at(day, 9, 5))
            set_log_time(log_activity(self.staff, ActivityLog.Action.LOGGED_OUT, "Logged out"), at(day, 19, 30))
        set_log_time(log_activity(self.owner, ActivityLog.Action.PRICE_CHANGED, "Pulsatilla 200C: ₹130.00 → ₹140.00", warn=True),
                     at(today - timedelta(days=18), 14))
        set_log_time(log_activity(self.owner, ActivityLog.Action.SETTINGS_CHANGED, "Expiry alert set to 30 days before expiry"),
                     at(today - timedelta(days=100), 11))
        log_activity(self.staff, ActivityLog.Action.LOGGED_IN, "Logged in")
