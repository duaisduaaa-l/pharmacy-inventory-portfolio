from django.contrib import admin

from .models import ActivityLog, StoreProfile, StoreSettings


class ViewOnlyMixin:
    """The admin site is for LOOKING at records. Every change goes through the app itself, where the rules
    are checked and the Activity Log is written. A change made here would skip both, so none is allowed."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ViewOnlyAdmin(ViewOnlyMixin, admin.ModelAdmin):
    pass


@admin.register(StoreSettings)
class StoreSettingsAdmin(ViewOnlyAdmin):  # changed in Users & Settings, where it is logged
    pass


@admin.register(StoreProfile)
class StoreProfileAdmin(ViewOnlyAdmin):  # changed in Users & Settings, where it is logged
    list_display = ("system", "name", "phone", "licence_no")


@admin.register(ActivityLog)
class ActivityLogAdmin(ViewOnlyAdmin):
    list_display = ("time", "user_name", "role", "action", "detail", "warn")
    list_filter = ("action", "role", "warn")
    search_fields = ("user_name", "detail")
    date_hierarchy = "time"
