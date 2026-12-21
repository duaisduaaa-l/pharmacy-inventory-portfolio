"""Every API route, every method, as nobody / Receptionist / Owner: the answers must match what the view's permission classes say.

If someone adds a route and forgets its permission, or loosens one, this fails. What each route needs is read from the
view itself (IsOwner, AllowAny ...), so the test never has to be updated by hand when a route is added.
"""
from types import SimpleNamespace

from django.test import Client
from rest_framework.permissions import AllowAny
from rest_framework.test import APIClient

from core.permissions import IsAppUser, IsLoggedIn, IsOwner
from core.test_input_robustness import StoreTestCase, api_routes

METHODS = ("get", "post", "put", "patch", "delete")

# The routes that must be for the Owner only. This list is written by hand ON PURPOSE: the permission of a route is read from the
# view, so a view that was loosened by mistake would still agree with itself. Loosening one of these, or adding a new
# Owner-only route, makes the test below fail until a person has looked at it and changed this list.
OWNER_ONLY = [
    "GET api/users/", "POST api/users/", "PATCH api/users/<int:pk>/", "POST api/users/<int:pk>/set-active/",
    "POST api/users/<int:pk>/reset-password/", "PATCH api/store/", "GET api/activity/", "GET api/activity/summary/",
    "POST api/history/preview/", "POST api/history/delete/", "POST api/dealers/", "GET api/dealers/dues/",
    "PATCH api/medicines/<int:pk>/", "DELETE api/medicines/<int:pk>/", "POST api/batches/<int:pk>/remove/", "GET api/purchases/",
    "POST api/purchases/<int:pk>/payments/", "GET api/bills/summary/", "POST api/bills/<int:pk>/cancel/",
    "POST api/bills/<int:pk>/keep/", "GET api/reports/overview/", "GET api/reports/sales/",
]


class EveryRouteChecksWhoIsAskingTests(StoreTestCase):
    def needs(self, view, method):
        v = view()
        v.request = SimpleNamespace(method=method.upper())
        perms = v.get_permissions()
        if any(isinstance(p, AllowAny) for p in perms):
            return "public"
        return "owner" if any(isinstance(p, IsOwner) for p in perms) else "user"

    def call(self, user, method, path):
        client = Client() if user is None else APIClient()
        if user is not None:
            client.force_login(user)
        body = {"content_type": "application/json"}
        if method in ("post", "put", "patch"):
            return getattr(client, method)(path, data="{}", **body) if user is None else getattr(client, method)(path, {}, format="json")
        return getattr(client, method)(path)

    def test_the_answer_for_nobody_receptionist_and_owner_matches_the_permission_of_the_view(self):
        checked, wrong = 0, []
        for route, view in api_routes():
            path = self.ids(route)
            for method in METHODS:
                if not hasattr(view, method):
                    continue
                need = self.needs(view, method)
                anonymous, receptionist, owner = (self.call(u, method, path).status_code for u in (None, self.staff, self.owner))
                checked += 1
                if need == "public":
                    if anonymous == 401:
                        wrong.append(f"{method.upper()} {path}: a public route refused nobody with 401")
                    continue
                if anonymous != 401:
                    wrong.append(f"{method.upper()} {path}: nobody got {anonymous} (must be 401)")
                if need == "owner" and receptionist != 403:
                    wrong.append(f"{method.upper()} {path}: a Receptionist got {receptionist} on an Owner-only route (must be 403)")
                if need == "owner" and owner in (401, 403):
                    wrong.append(f"{method.upper()} {path}: the Owner was refused ({owner})")
                if need == "user" and receptionist in (401, 403):
                    wrong.append(f"{method.upper()} {path}: a Receptionist was refused ({receptionist}) on a route for every user")
        self.assertEqual(wrong, [])
        self.assertGreater(checked, 40, "the route list was not found")

    def test_exactly_these_routes_are_for_the_owner_only(self):
        actual = sorted(f"{method.upper()} {route}" for route, view in api_routes() for method in METHODS
                        if hasattr(view, method) and self.needs(view, method) == "owner")
        self.assertEqual(actual, sorted(OWNER_ONLY),
                         "a route became Owner-only or stopped being Owner-only: decide on purpose, then change OWNER_ONLY")

    def test_only_these_routes_are_open_to_nobody(self):
        """If a new route shows up here, somebody must have decided on purpose that it needs no login."""
        public = sorted(f"{method.upper()} /{route}" for route, view in api_routes() for method in METHODS
                        if hasattr(view, method) and self.needs(view, method) == "public")
        self.assertEqual(public, ["GET /api/public/", "POST /api/auth/forgot/request/", "POST /api/auth/forgot/verify/", "POST /api/auth/login/"])

    def test_the_routes_for_every_user_all_wait_until_the_first_password_is_set(self):
        """A user with a temporary password may only change it; every other route must refuse him."""
        self.staff.must_change_password = True
        self.staff.save()
        allowed_while_changing = {"/api/auth/logout/", "/api/auth/set-password/", "/api/auth/me/"}
        client = APIClient()
        client.force_login(self.staff)
        leaks = []
        for route, view in api_routes():
            path = self.ids(route)
            for method in METHODS:
                if not hasattr(view, method) or self.needs(view, method) == "public" or path in allowed_while_changing:
                    continue
                answer = getattr(client, method)(path) if method == "get" else getattr(client, method)(path, {}, format="json")
                if answer.status_code not in (401, 403, 404):
                    leaks.append(f"{method.upper()} {path} -> {answer.status_code}")
        self.assertEqual(leaks, [])
