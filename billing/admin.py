from django.contrib import admin

from core.admin import ViewOnlyAdmin

from .models import Bill, BillItem, BillNumberCounter


class BillItemInline(admin.TabularInline):
    model = BillItem
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Bill)
class BillAdmin(ViewOnlyAdmin):  # bills are never edited or deleted by hand
    list_display = ("number", "created_at", "patient_name", "total", "status", "created_by_name")
    list_filter = ("status",)
    search_fields = ("patient_name", "patient_phone", "number")
    inlines = [BillItemInline]


@admin.register(BillNumberCounter)
class BillNumberCounterAdmin(ViewOnlyAdmin):
    list_display = ("last_number",)
