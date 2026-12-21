"""Main URL list. Each app adds its own URLs here in later phases."""
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.urls import include, path

from core.views import index

# The admin has no password form of its own: its login page sends people to the app's login page,
# which has the "5 wrong tries, locked for 15 minutes" rule. An Owner who is already logged in gets straight in.
admin.site.login = staff_member_required(admin.site.login, login_url="/")

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("core.urls")),
    path("api/", include("inventory.urls")),
    path("api/", include("billing.urls")),
    path("favicon.ico", lambda request: HttpResponse(status=204)),  # browsers ask for it; the page has its own icon
    path("", index),  # the single page; the screens are drawn by static/js/app.js
]
