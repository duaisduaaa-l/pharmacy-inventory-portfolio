from django.contrib import admin

from core.admin import ViewOnlyAdmin

from .models import Batch, Dealer, Medicine, Payment, Purchase, PurchaseItem


@admin.register(Dealer)
class DealerAdmin(ViewOnlyAdmin):
    list_display = ("name", "contact_person", "phone")
    search_fields = ("name", "contact_person", "phone")


@admin.register(Medicine)
class MedicineAdmin(ViewOnlyAdmin):  # a price change here would not be logged
    list_display = ("name", "company", "type", "price", "low_stock_limit", "is_active")
    list_filter = ("type", "is_active", "company")
    search_fields = ("name", "company")


@admin.register(Batch)
class BatchAdmin(ViewOnlyAdmin):  # stock changes only through Stock In / Bills
    list_display = ("medicine", "batch_no", "expiry", "qty_left", "buy_price", "dealer", "removed")
    list_filter = ("removed", "dealer")
    search_fields = ("medicine__name", "batch_no")


class PurchaseItemInline(admin.TabularInline):
    model = PurchaseItem
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Purchase)
class PurchaseAdmin(ViewOnlyAdmin):
    list_display = ("bill_no", "dealer", "bill_date", "status", "amount_paid")
    list_filter = ("status", "dealer")
    search_fields = ("bill_no", "dealer__name")
    inlines = [PurchaseItemInline]


@admin.register(Payment)
class PaymentAdmin(ViewOnlyAdmin):
    list_display = ("purchase", "amount", "date", "mode", "reference")
    list_filter = ("mode",)
