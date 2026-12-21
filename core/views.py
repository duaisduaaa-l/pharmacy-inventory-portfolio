from django.conf import settings
from django.db import transaction
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from billing.models import BillNumberCounter

from . import demo
from .activity import log_activity
from .models import ActivityLog, StoreProfile, StoreSettings, store_label
from .permissions import IsAppUser, IsOwner
from .serializers import StoreUpdateSerializer


@ensure_csrf_cookie  # the page sets the CSRF cookie that the JavaScript sends back with every change
def index(request):
    """The single page of the app (the approved demo UI). All data comes from /api/."""
    return render(request, "index.html")


class PublicInfoView(APIView):
    """What the login screen needs before anyone is logged in: store name and colour theme."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        store = StoreSettings.load()
        info = {"storeName": store.store_name, "theme": store.theme}
        if settings.DEMO_MODE:  # the login page shows the sample accounts and a "Demo" banner
            info["demo"] = demo.public_info()
        return Response(info)


def store_json(s):
    next_numbers = BillNumberCounter.next_numbers()
    return {
        # clinic: the main (Homeopathic) store and the owner. stores: all four stores, each with the details printed on its bills.
        "clinic": {"name": s.store_name, "doctor": s.owner_name, "phone": s.phone, "address": s.address, "licence": s.licence_no,
                   "gstin": s.gstin, "footer": s.footer},
        # nextNumber is only shown (the bill counters are changed only by saving a bill)
        "stores": [{"system": i.system, "label": store_label(i.system), "name": i.name, "phone": i.phone, "address": i.address,
                    "licence": i.licence, "gstin": i.gstin, "footer": i.footer, "nextNumber": next_numbers[i.system]}
                   for i in s.infos()],
        "settings": {"expiryDays": s.expiry_alert_days, "billPaper": s.bill_paper_size},
        "theme": s.theme,
    }


class StoreView(APIView):
    """GET: store details (printed on bills), settings and colour theme, for any logged-in user.
    PATCH: change them. Owner only. Each part can be sent alone: {"clinic": {...}}, {"stores": [...]}, {"settings": {...}}, {"theme": "navy"}."""

    def get_permissions(self):
        return [IsAppUser()] if self.request.method == "GET" else [IsOwner()]

    def get(self, request):
        return Response(store_json(StoreSettings.load()))

    @transaction.atomic  # the main store, the other stores and the settings are saved together or not at all
    def patch(self, request):
        data = StoreUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        s = StoreSettings.load()
        details_changed = False
        if "clinic" in d:
            c = d["clinic"]
            new = {"store_name": " ".join(c["name"].split()), "owner_name": c["doctor"].strip(),
                   "phone": c["phone"].strip(), "address": c["address"].strip()}
            if "licence" in c:
                new["licence_no"] = c["licence"].strip()
            for key in ("gstin", "footer"):
                if key in c:
                    new[key] = c[key].strip()
            details_changed = any(getattr(s, k) != v for k, v in new.items())
            for k, v in new.items():
                setattr(s, k, v)
        for entry in d.get("stores", []):  # the details of any of the four stores (the Homeopathic one is the main store)
            new = {"name": " ".join(entry["name"].split())}
            for key, field in (("phone", "phone"), ("address", "address"), ("licence", "licence_no"), ("gstin", "gstin"), ("footer", "footer")):
                if key in entry:
                    new[field] = entry[key].strip()
            if entry["system"] == "Homeopathic":
                target, names = s, {"name": "store_name"}
            else:
                target = StoreProfile.objects.get_or_create(system=entry["system"], defaults={"name": new["name"]})[0]
                names = {"name": "name"}
            changes = {names.get(k, k): v for k, v in new.items()}
            if any(getattr(target, k) != v for k, v in changes.items()):
                details_changed = True
                for k, v in changes.items():
                    setattr(target, k, v)
                if target is not s:
                    target.save()
        part = d.get("settings", {})
        if "billPaper" in part:
            details_changed = details_changed or s.bill_paper_size != part["billPaper"]
            s.bill_paper_size = part["billPaper"]
        expiry_changed = "expiryDays" in part and s.expiry_alert_days != part["expiryDays"]
        if "expiryDays" in part:
            s.expiry_alert_days = part["expiryDays"]
        theme_changed = "theme" in d and s.theme != d["theme"]
        if "theme" in d:
            s.theme = d["theme"]
        s.save()
        if details_changed:
            log_activity(request.user, ActivityLog.Action.STORE_UPDATED, "Store details changed")
        if expiry_changed:
            log_activity(request.user, ActivityLog.Action.SETTINGS_CHANGED,
                         f"Expiry alert set to {s.expiry_alert_days} days before expiry")
        if theme_changed:
            log_activity(request.user, ActivityLog.Action.THEME_CHANGED, f"App colours changed to {s.theme}")
        return Response(store_json(s))
