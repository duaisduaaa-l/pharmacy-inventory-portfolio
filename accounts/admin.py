from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from django.contrib.auth.models import Group

from core.admin import ViewOnlyMixin

from .models import User

admin.site.unregister(Group)  # the two groups (Owner, Receptionist) are kept in step by the app itself


@admin.register(User)
class AppUserAdmin(ViewOnlyMixin, UserAdmin):
    """Users can be looked at here. They are added, edited, deactivated and given passwords only in the app
    (Users & Settings), so every such change is in the Activity Log and nobody is ever deleted."""

    list_display = ("username", "name", "email", "phone", "role", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("username", "name", "email", "phone")
    ordering = ("name",)

    # Replace the default first/last name layout with our own fields.
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Personal info", {"fields": ("name", "email", "phone", "photo")}),
        ("Role and access", {"fields": ("role", "is_active", "must_change_password", "is_staff", "is_superuser")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("username", "name", "email", "phone", "role", "password1", "password2"),
        }),
    )
