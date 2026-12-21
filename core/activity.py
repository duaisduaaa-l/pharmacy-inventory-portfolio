"""The ONE place where activity log lines are written."""
from .models import ActivityLog


def log_activity(user, action, detail="", warn=False):
    """Add a line to the activity log.

    user:   the User who did it (None means "System", e.g. a scheduled job).
    action: one of ActivityLog.Action (a typo raises an error instead of saving junk).
    detail: short text, e.g. "Bill #1001 for Ravi, 2 medicines, ₹120.00".
    warn:   True for lines that should be highlighted.
    """
    if action not in ActivityLog.Action.values:
        raise ValueError(f"Unknown activity action: {action!r}")
    return ActivityLog.objects.create(
        user=user if getattr(user, "pk", None) else None,
        user_name=user.name if getattr(user, "pk", None) else "System",
        role=user.role if getattr(user, "pk", None) else "",
        action=action,
        detail=detail,
        warn=warn,
    )
