from django.contrib.auth.models import AbstractUser, Group, UserManager
from django.db import models

from .validators import phone_validator, username_validator


class AppUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # Anyone made with `createsuperuser` is an Owner (they need the Owner's full access).
        extra_fields.setdefault("role", User.Role.OWNER)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    """The app's user. Built on Django's AbstractUser, so login, hashed passwords,
    permissions and the admin all work as usual.

    Changes from the default Django user:
    - one `name` field instead of first name / last name
    - email and phone are required, email is unique
    - username is lowercase only
    - a `role` (Owner or Receptionist) and a `must_change_password` flag
    """

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        RECEPTIONIST = "receptionist", "Receptionist"

    # Remove Django's first_name / last_name; we use `name`.
    first_name = None
    last_name = None

    name = models.CharField(max_length=100)
    username = models.CharField(
        max_length=50,
        unique=True,
        validators=[username_validator],
        error_messages={"unique": "This username is already taken."},
    )
    email = models.EmailField(unique=True, error_messages={"unique": "This email is already used."})
    phone = models.CharField(max_length=10, validators=[phone_validator])
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.RECEPTIONIST)
    photo = models.ImageField(upload_to="profile_photos/", blank=True)
    # True when the Owner gave a temporary password; the user must set their own at first login.
    must_change_password = models.BooleanField(default=False)

    # `is_active` and `last_login` already come from Django's AbstractUser.

    # Used by `createsuperuser`; the first-owner command is added in Phase 2.
    REQUIRED_FIELDS = ["email", "name", "phone"]

    objects = AppUserManager()

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        # Keep usernames and emails lowercase so "Staff1" and "staff1" can never be two users.
        self.username = (self.username or "").strip().lower()
        self.email = (self.email or "").strip().lower()
        # The Django admin site is for the Owner only: owners get admin access,
        # receptionists never do (this is re-applied on every save).
        is_owner = self.role == self.Role.OWNER
        self.is_staff = is_owner
        self.is_superuser = is_owner
        super().save(*args, **kwargs)
        self.sync_group()

    def sync_group(self):
        """Keep the user in exactly one Django group: "Owner" or "Receptionist"."""
        group, _ = Group.objects.get_or_create(name=self.get_role_display())
        self.groups.set([group])

    def get_full_name(self):
        return self.name

    def get_short_name(self):
        return self.name

    @property
    def is_owner(self):
        return self.role == self.Role.OWNER

    def __str__(self):
        return f"{self.name} ({self.username})"


class PasswordResetOTP(models.Model):
    """A 6-digit code emailed to a user who forgot their password.

    Only a hash of the code is stored (never the code itself). A code works once,
    expires after 10 minutes and is blocked after 5 wrong tries.
    """

    LIFETIME_MINUTES = 10
    MAX_ATTEMPTS = 5

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)  # also set when a new code replaces it or tries run out

    class Meta:
        indexes = [models.Index(fields=["user", "-created_at"])]
