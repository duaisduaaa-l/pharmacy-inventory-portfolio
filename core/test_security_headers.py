"""Security headers on every response, and the cookie settings."""
import io
import tempfile

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import User

FEATURES_OFF = ("accelerometer", "autoplay", "camera", "display-capture", "encrypted-media", "fullscreen", "geolocation", "gyroscope",
                "hid", "magnetometer", "microphone", "midi", "payment", "picture-in-picture", "publickey-credentials-get",
                "screen-wake-lock", "serial", "usb", "xr-spatial-tracking")


class HeaderTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", password="Strong#123", name="Owner", email="owner@example.com",
                                              phone="9000000001", role=User.Role.OWNER)
        self.api = APIClient()
        self.api.force_login(self.owner)

    def test_every_unused_browser_feature_is_switched_off(self):
        policy = Client().get("/")["Permissions-Policy"]
        for feature in FEATURES_OFF:
            self.assertIn(f"{feature}=()", policy)

    def test_cross_origin_resource_policy_is_same_origin_on_pages_api_and_static_files(self):
        for response in (Client().get("/"), Client().get("/api/public/"), self.api.get("/api/bills/"),
                         Client().get("/static/js/app.js"), Client().get("/does-not-exist/")):
            self.assertEqual(response["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertIn("camera=()", response["Permissions-Policy"])

    def test_api_answers_are_never_cached(self):
        for response in (self.api.get("/api/bills/"), self.api.get("/api/stock/"), self.api.get("/api/auth/me/"),
                         Client().get("/api/public/"), Client().get("/api/bills/"),  # 401
                         self.api.get("/api/bills/999999/"),  # 404
                         self.api.post("/api/bills/", {}, format="json")):  # 400
            self.assertEqual(response["Cache-Control"], "no-store", response.request["PATH_INFO"])

    def test_the_page_and_the_static_files_keep_their_normal_caching(self):
        self.assertNotIn("no-store", Client().get("/").get("Cache-Control", ""))
        self.assertNotIn("no-store", Client().get("/static/css/app.css").get("Cache-Control", ""))

    def test_a_profile_photo_keeps_its_own_private_cache_rule(self):
        buffer = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buffer, "PNG")
        with override_settings(MEDIA_ROOT=tempfile.mkdtemp()):
            self.api.post("/api/auth/me/photo/", {"photo": SimpleUploadedFile("a.png", buffer.getvalue())}, format="multipart")
            response = self.api.get(f"/api/users/{self.owner.pk}/photo/")
        self.assertEqual(response["Cache-Control"], "private, max-age=86400")
        self.assertEqual(response["Cross-Origin-Resource-Policy"], "same-origin")

    def test_the_older_headers_are_still_there(self):
        response = Client().get("/")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(response["Cross-Origin-Opener-Policy"], "same-origin")
        self.assertIn("script-src 'self';", response["Content-Security-Policy"])


class CookieSettingsTests(TestCase):
    def test_cookie_flags_are_written_out_and_the_login_cookie_is_hidden_from_javascript(self):
        self.assertIs(settings.SESSION_COOKIE_HTTPONLY, True)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")
        # The CSRF cookie is the one JavaScript must read (it sends the token back in a header).
        self.assertIs(settings.CSRF_COOKIE_HTTPONLY, False)

    def test_the_login_cookie_really_is_httponly_and_samesite(self):
        User.objects.create_user(username="owner", password="Strong#123", name="Owner", email="owner@example.com",
                                 phone="9000000001", role=User.Role.OWNER)
        client = Client(enforce_csrf_checks=True)
        client.get("/")
        token = client.cookies["csrftoken"].value
        client.post("/api/auth/login/", {"username": "owner", "password": "Strong#123"}, content_type="application/json",
                    HTTP_X_CSRFTOKEN=token)
        session = client.cookies["sessionid"]
        self.assertTrue(session["httponly"])
        self.assertEqual(session["samesite"], "Lax")
        self.assertFalse(client.cookies["csrftoken"]["httponly"])
