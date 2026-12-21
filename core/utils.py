"""Small helpers shared by several apps."""
import calendar
from datetime import date


def end_of_month(value):
    """Return the last day of the month for a date or a "YYYY-MM" / "YYYY-MM-DD" string.

    Batch expiry and manufacturing dates are always stored as the last day of the month,
    e.g. end_of_month("2027-02") -> date(2027, 2, 28).
    """
    if isinstance(value, str):
        parts = value.strip().split("-")
        year, month = int(parts[0]), int(parts[1])
    else:
        year, month = value.year, value.month
    return date(year, month, calendar.monthrange(year, month)[1])


def fmt_date(value):
    """16 Nov 2026 (the app's date style, used in activity log text)."""
    return f"{value.day} {value:%b %Y}"


def parse_date(text):
    """"2026-11-16" -> date, or None when empty or not a date (a bad filter is simply ignored)."""
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None
