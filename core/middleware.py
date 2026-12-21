"""Extra security headers on every response, and a guard against NUL bytes in query strings."""
from django.conf import settings
from django.http import JsonResponse

# Only scripts from our own site may run (no inline scripts, no outside scripts), so even if some text
# were ever shown without escaping, the browser would not run a script hidden in it.
# Styles may be inline because the screens set style="..." attributes; Google Fonts is the only outside host.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


# Every browser feature the app does not use is switched off, so even injected code could not use the camera, the
# microphone, the location, USB devices and so on.
PERMISSIONS_POLICY = ", ".join(f"{feature}=()" for feature in (
    "accelerometer", "autoplay", "camera", "display-capture", "encrypted-media", "fullscreen", "geolocation", "gyroscope", "hid",
    "magnetometer", "microphone", "midi", "payment", "picture-in-picture", "publickey-credentials-get", "screen-wake-lock",
    "serial", "usb", "xr-spatial-tracking"))


class NullByteGuardMiddleware:
    """A NUL character (%00) in a search box or filter would reach PostgreSQL, which cannot store it and answers with a
    server error (and an error e-mail). Nothing legitimate contains one, so a request that has one gets a plain 400."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        for key, values in request.GET.lists():
            if "\x00" in key or any("\x00" in value for value in values):
                return JsonResponse({"detail": "The search or filter contains a character that is not allowed."}, status=400)
        return self.get_response(request)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # The Django admin has its own inline scripts, so it is left out (it is Owner only and on a secret URL).
        in_admin = request.path.lstrip("/").startswith(settings.ADMIN_URL)
        if settings.CSP_ENABLED and not in_admin and "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = CSP
        response.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        # Our pages, scripts and photos may only be used by our own site (blocks other sites from embedding them).
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        # Patient names, bills and stock must never sit in a browser or proxy cache (the photo view sets its own rule).
        if request.path.startswith("/api/"):
            response.setdefault("Cache-Control", "no-store")
        return response
