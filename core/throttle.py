"""Simple rate limiting and lockout, using Django's cache (a database table, see CACHES in settings).

Used for: login lockout (5 wrong tries -> locked 15 minutes) and the forgot-password limits.
Keys are hashed, so any text a user types is safe to use as part of a key.
"""
import hashlib
import time

from django.conf import settings
from django.core.cache import cache


def _key(kind, scope, value):
    digest = hashlib.sha256(str(value).encode()).hexdigest()[:32]
    return f"throttle:{kind}:{scope}:{digest}"


def client_ip(request):
    """The visitor's IP address. Behind our own Nginx/PythonAnywhere proxy the real address is in
    X-Forwarded-For, but that header is only trusted when TRUST_PROXY_HEADERS=True in .env."""
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def is_locked(scope, value):
    return cache.get(_key("lock", scope, value)) is not None


def _count(counter, window_seconds):
    """Add 1 to a counter that lives for `window_seconds` from its FIRST hit, and return the new count.

    cache.incr() is not used: it would restart the timer with Django's default of 5 minutes on every hit,
    so the "15 minutes" window would quietly become 5. The end time is stored next to the count instead."""
    now = time.time()
    count, ends = cache.get(counter) or (0, now + window_seconds)
    if ends <= now:  # the old window is over
        count, ends = 0, now + window_seconds
    count += 1
    cache.set(counter, (count, ends), timeout=max(1, int(ends - now) + 1))
    return count


def record_failure(scope, value, limit, lock_seconds, window_seconds=None):
    """Count one failure. When `limit` failures happen within `window_seconds` (default: `lock_seconds`), lock for
    `lock_seconds`."""
    counter = _key("fail", scope, value)
    count = _count(counter, window_seconds or lock_seconds)
    if count >= limit:
        cache.set(_key("lock", scope, value), 1, timeout=lock_seconds)
        cache.delete(counter)
    return count


def remember(scope, value, seconds):
    """Remember something good for `seconds` (for example "this person has logged in from this address before")."""
    cache.set(_key("known", scope, value), 1, timeout=seconds)


def is_remembered(scope, value):
    return cache.get(_key("known", scope, value)) is not None


def clear(scope, value):
    cache.delete(_key("fail", scope, value))
    cache.delete(_key("lock", scope, value))


def allow(scope, value, limit, window_seconds):
    """Allow at most `limit` calls per `window_seconds`. Returns False once the limit is passed."""
    return _count(_key("hit", scope, value), window_seconds) <= limit
