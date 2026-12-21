"""Extra checks that run with `python manage.py check --deploy` (run it before going live)."""
from django.conf import settings
from django.core import checks

from core import backup_crypto


@checks.register(checks.Tags.security, deploy=True)
def deployment_hygiene(app_configs, **kwargs):
    issues = []
    if settings.ADMIN_URL == "admin/":
        issues.append(checks.Warning(
            "The Django admin is on the default address /admin/.",
            hint="Put a hard-to-guess ADMIN_URL in .env, for example ADMIN_URL=manage-7f3k9q/",
            id="core.W001"))
    if settings.EMAIL_BACKEND.endswith("console.EmailBackend"):
        issues.append(checks.Warning(
            "Emails are only printed, not sent (EMAIL_BACKEND is the console backend).",
            hint="Forgot-password codes and the weekly backup email need real email: set the EMAIL_* values in .env.",
            id="core.W002"))
    if not settings.ADMINS:
        issues.append(checks.Warning(
            "ADMINS is empty, so nobody is emailed when the server has an error.",
            hint="Set ADMINS=Name:email@example.com in .env.",
            id="core.W003"))
    problem = backup_crypto.passphrase_problem(settings.BACKUP_PASSPHRASE)
    if problem:
        issues.append(checks.Warning(
            f"The weekly backup e-mail will not be sent. {problem}",
            hint="Make one with: " + backup_crypto.HOW_TO_MAKE_A_PASSPHRASE + " and set BACKUP_PASSPHRASE in .env. Keep a copy outside the server.",
            id="core.W004"))
    return issues
