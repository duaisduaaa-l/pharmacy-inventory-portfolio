from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class System(models.TextChoices):
    """The kind of medicine. Every medicine belongs to exactly one system, and every system is one store of its own:
    its own name, address, licence number and its own series of bill numbers."""

    HOMEOPATHIC = "Homeopathic", "Homeopathic"
    AYURVEDIC = "Ayurvedic", "Ayurvedic"
    ALLOPATHIC = "Allopathic", "Allopathic"
    ELECTROHOMEOPATHIC = "Electrohomeopathic", "Electrohomeopathic"


# The order bills are made in when one cart has medicines of more than one system (also the order of the filter buttons).
SYSTEM_ORDER = [System.HOMEOPATHIC, System.AYURVEDIC, System.ALLOPATHIC, System.ELECTROHOMEOPATHIC]

# The short name of each store, written beside a bill number: "Homeopathic #1004", "Pharmacy #1001".
# (static/js/app.js has the same list in STORE_LABEL; a test keeps the two equal.)
STORE_LABEL = {
    System.HOMEOPATHIC: "Homeopathic", System.AYURVEDIC: "Ayurvedic",
    System.ALLOPATHIC: "Pharmacy", System.ELECTROHOMEOPATHIC: "Electrohomeopathic",
}
# The name a store has until the Owner types the real one in Users & Settings. (Real names are never part of the code.)
DEFAULT_STORE_NAMES = {
    System.AYURVEDIC: "My Ayurvedic Store", System.ALLOPATHIC: "My Pharmacy", System.ELECTROHOMEOPATHIC: "My Electrohomeopathic Store",
}


def store_label(system):
    return STORE_LABEL.get(system, str(system))


def bill_ref(system, number):
    """How a bill is named on screens and in the Activity Log: the store, then its own number."""
    return f"{store_label(system)} #{number}"


class StoreInfo:
    """What is printed on a bill of one store. Only what is filled in is printed: an empty line is simply left out.
    The stores are separate businesses, so nothing is ever borrowed from another store (not its phone, address, licence or GSTIN)."""

    def __init__(self, system, name, phone, address, licence, gstin, footer):
        self.system, self.name, self.phone, self.address = system, name, phone, address
        self.licence, self.gstin, self.footer = licence, gstin, footer


class StoreSettings(models.Model):
    """Store details and app settings. There is only ever ONE row (pk=1).

    Use `StoreSettings.load()` to get it. The store name, owner name, phone and
    address are printed at the top of every bill.
    """

    class PaperSize(models.TextChoices):
        A2 = "A2", "A2"
        A3 = "A3", "A3"
        A4 = "A4", "A4"
        A5 = "A5", "A5"
        A6 = "A6", "A6"

    class Theme(models.TextChoices):
        TEAL = "teal", "Teal"
        PINK = "pink", "Pink"
        BLACK = "black", "Black"
        NAVY = "navy", "Navy"
        PLUM = "plum", "Plum"
        DARK = "dark", "Dark"

    # The Homeopathic store is the MAIN store: store_name, phone, address and licence_no below are its details, and its name
    # is also the name shown on the login page and in the menu. The other stores keep theirs in StoreProfile.
    # The real names are typed by the Owner in Users & Settings, they are never part of the code.
    store_name = models.CharField(max_length=100, default="My Homeopathic Store")
    owner_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=255, blank=True)
    licence_no = models.CharField(max_length=100, blank=True)  # of the Homeopathic store
    gstin = models.CharField(max_length=15, blank=True)        # optional, printed on its bills when filled
    footer = models.CharField(max_length=150, blank=True)      # optional line at the bottom of its bills
    # Batches expiring within this many days are shown as "Near expiry".
    expiry_alert_days = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(1), MaxValueValidator(365)]
    )
    bill_paper_size = models.CharField(max_length=2, choices=PaperSize.choices, default=PaperSize.A5)
    theme = models.CharField(max_length=10, choices=Theme.choices, default=Theme.TEAL)

    class Meta:
        verbose_name = "store settings"
        verbose_name_plural = "store settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # force the single row
        kwargs.pop("force_insert", None)  # so a second create() updates the row instead of failing
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        """Get the settings row, creating it with defaults the first time."""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def infos(self):
        """The four stores as StoreInfo, in SYSTEM_ORDER. A store that has no StoreProfile row yet gets one with the placeholder name."""
        profiles = {p.system: p for p in StoreProfile.objects.all()}
        result = []
        for system in SYSTEM_ORDER:
            if system == System.HOMEOPATHIC:
                name, phone, address, licence, gstin, footer = self.store_name, self.phone, self.address, self.licence_no, self.gstin, self.footer
            else:
                profile = profiles.get(system) or StoreProfile.objects.get_or_create(
                    system=system, defaults={"name": DEFAULT_STORE_NAMES[system]})[0]
                name, phone, address, licence, gstin, footer = profile.name, profile.phone, profile.address, profile.licence_no, profile.gstin, profile.footer
            result.append(StoreInfo(system, name, phone, address, licence, gstin, footer))
        return result

    def info(self, system):
        return next(i for i in self.infos() if i.system == system)

    def name_for(self, system):
        """The store name printed on a bill of this system."""
        return self.info(system).name


class StoreProfile(models.Model):
    """Name, phone, address, licence number, GSTIN and footer line of one of the OTHER stores (Ayurvedic, Allopathic,
    Electrohomeopathic). The Homeopathic store is the main store: its details are in StoreSettings. Everything but the name may
    stay empty, and an empty one is simply not printed (nothing is borrowed from the main store). The Owner edits all of this
    in Users & Settings."""

    system = models.CharField(max_length=20, choices=System.choices, unique=True)
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=255, blank=True)
    licence_no = models.CharField(max_length=100, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    footer = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.system}: {self.name}"

    def __str__(self):
        return self.store_name


class ActivityLogQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("The activity log cannot be edited.")

    def bulk_update(self, *args, **kwargs):
        raise TypeError("The activity log cannot be edited.")


class ActivityLog(models.Model):
    """One line of the audit trail: who did what and when.

    - Nobody can edit it: saving an existing row or updating rows raises an error.
    - Write to it ONLY through `core.activity.log_activity(...)`.
    - Deleting is only done by the Owner's "Delete history" feature (queryset delete).
    """

    class Action(models.TextChoices):
        LOGGED_IN = "Logged in", "Logged in"
        LOGGED_OUT = "Logged out", "Logged out"
        BILL_CREATED = "Bill created", "Bill created"
        CANCEL_REQUEST = "Cancel request", "Cancel request"
        CANCEL_REJECTED = "Cancel rejected", "Cancel rejected"
        BILL_CANCELLED = "Bill cancelled", "Bill cancelled"
        STOCK_ADDED = "Stock added", "Stock added"
        ORDER_PLACED = "Order placed", "Order placed"
        ORDER_RECEIVED = "Order received", "Order received"
        EXPIRED_STOCK_REMOVED = "Expired stock removed", "Expired stock removed"
        PAYMENT_RECORDED = "Payment recorded", "Payment recorded"
        MEDICINE_ADDED = "Medicine added", "Medicine added"
        MEDICINE_EDITED = "Medicine edited", "Medicine edited"
        MEDICINE_DELETED = "Medicine deleted", "Medicine deleted"
        PRICE_CHANGED = "Price changed", "Price changed"
        DEALER_ADDED = "Dealer added", "Dealer added"
        IMPORTED = "Imported from file", "Imported from file"
        USER_ADDED = "User added", "User added"
        ROLE_CHANGED = "Role changed", "Role changed"
        USER_DEACTIVATED = "User deactivated", "User deactivated"
        USER_ACTIVATED = "User activated", "User activated"
        PASSWORD_RESET = "Password reset", "Password reset"
        PASSWORD_CHANGED = "Password changed", "Password changed"
        PROFILE_UPDATED = "Profile updated", "Profile updated"
        PHOTO_CHANGED = "Photo changed", "Photo changed"
        STORE_UPDATED = "Store details updated", "Store details updated"
        SETTINGS_CHANGED = "Settings changed", "Settings changed"
        THEME_CHANGED = "Theme changed", "Theme changed"
        HISTORY_DELETED = "History deleted", "History deleted"

    # Colour of the badge on the Activity Log screen (same codes as the demo).
    KINDS = {
        Action.LOGGED_IN: "gry", Action.LOGGED_OUT: "gry",
        Action.BILL_CREATED: "tl",
        Action.CANCEL_REQUEST: "amb", Action.CANCEL_REJECTED: "gry", Action.BILL_CANCELLED: "red",
        Action.STOCK_ADDED: "grn", Action.ORDER_PLACED: "blu", Action.ORDER_RECEIVED: "grn",
        Action.EXPIRED_STOCK_REMOVED: "red", Action.PAYMENT_RECORDED: "grn",
        Action.MEDICINE_ADDED: "blu", Action.MEDICINE_EDITED: "blu", Action.MEDICINE_DELETED: "red",
        Action.PRICE_CHANGED: "red", Action.DEALER_ADDED: "blu", Action.IMPORTED: "blu",
        Action.USER_ADDED: "blu", Action.ROLE_CHANGED: "red", Action.USER_DEACTIVATED: "red",
        Action.USER_ACTIVATED: "grn", Action.PASSWORD_RESET: "amb", Action.PASSWORD_CHANGED: "gry",
        Action.PROFILE_UPDATED: "gry", Action.PHOTO_CHANGED: "gry",
        Action.STORE_UPDATED: "gry", Action.SETTINGS_CHANGED: "gry", Action.THEME_CHANGED: "gry",
        Action.HISTORY_DELETED: "red",
    }

    time = models.DateTimeField(auto_now_add=True, db_index=True)
    # The user link can become empty if a user is ever removed; the snapshot below keeps the name.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    user_name = models.CharField(max_length=100)
    role = models.CharField(max_length=20, blank=True)
    action = models.CharField(max_length=40, choices=Action.choices, db_index=True)
    detail = models.TextField(blank=True)
    warn = models.BooleanField(default=False)  # highlighted lines (price changes, cancel requests...)

    objects = ActivityLogQuerySet.as_manager()

    class Meta:
        ordering = ["-time", "-id"]

    @property
    def kind(self):
        return self.KINDS.get(self.action, "gry")

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("The activity log cannot be edited.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Single log lines cannot be deleted. Use the Owner's Delete history feature.")

    def __str__(self):
        return f"{self.time:%Y-%m-%d %H:%M} {self.user_name}: {self.action}"
