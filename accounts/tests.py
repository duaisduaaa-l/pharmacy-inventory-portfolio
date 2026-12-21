from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from .models import User


def make_user(**overrides):
    """Helper: a valid user, with any field overridden by the test."""
    data = dict(username="staff1", name="Staff1", email="staff1@example.com", phone="0000000001")
    data.update(overrides)
    return User.objects.create_user(password="Strong#123", **data)


class UserModelTests(TestCase):
    def test_username_and_email_are_saved_in_lowercase(self):
        user = make_user(username="Staff1", email="Staff1@Example.com")
        self.assertEqual(user.username, "staff1")
        self.assertEqual(user.email, "staff1@example.com")

    def test_default_role_is_receptionist_and_owner_flag(self):
        self.assertFalse(make_user().is_owner)
        owner = make_user(username="owner", email="d@example.com", role=User.Role.OWNER)
        self.assertTrue(owner.is_owner)

    def test_email_must_be_unique(self):
        make_user()
        with self.assertRaises(IntegrityError):
            make_user(username="other")  # same email as the first user

    def test_invalid_username_and_phone_are_rejected(self):
        for bad in ({"username": "has space"}, {"username": "bad@name"}, {"phone": "12345"}, {"phone": "98765abcde"}):
            user = User(username="ok.user", name="X", email="x@example.com", phone="0000000001")
            for field, value in bad.items():
                setattr(user, field, value)
            with self.assertRaises(ValidationError, msg=str(bad)):
                user.full_clean(exclude=["password"])

    def test_password_is_stored_hashed(self):
        user = make_user()
        self.assertNotEqual(user.password, "Strong#123")
        self.assertTrue(user.check_password("Strong#123"))


class RoleTests(TestCase):
    def test_user_is_put_in_the_group_of_their_role(self):
        user = make_user()
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Receptionist"])
        user.role = User.Role.OWNER
        user.save()
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Owner"])

    def test_only_owner_gets_admin_access(self):
        receptionist = make_user()
        owner = make_user(username="owner", email="d@example.com", role=User.Role.OWNER)
        self.assertFalse(receptionist.is_staff or receptionist.is_superuser)
        self.assertTrue(owner.is_staff and owner.is_superuser)

    def test_receptionist_cannot_open_admin(self):
        make_user()
        self.client.login(username="staff1", password="Strong#123")
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)  # sent to the admin login page

    def test_createsuperuser_makes_an_owner(self):
        user = User.objects.create_superuser("boss", "b@example.com", "Strong#123", name="Boss", phone="0000000001")
        self.assertEqual(user.role, User.Role.OWNER)


class CreateFirstOwnerCommandTests(TestCase):
    ARGS = dict(name="Test Owner", username="owner1", email="owner@example.com", phone="0000000001",
                store_name="Demo Homeopathic Store")

    def run_command(self, password="Strong#123", again=None, **overrides):
        from io import StringIO
        from unittest import mock

        from django.core.management import call_command

        args = {**self.ARGS, **overrides}
        with mock.patch("accounts.management.commands.create_first_owner.getpass", side_effect=[password, again or password]):
            call_command("create_first_owner", *[f"--{k.replace('_', '-')}={v}" for k, v in args.items()], stdout=StringIO())

    def test_creates_owner_store_and_log(self):
        from core.models import ActivityLog, StoreSettings

        self.run_command()
        owner = User.objects.get(username="owner1")
        self.assertEqual(owner.role, User.Role.OWNER)
        self.assertTrue(owner.check_password("Strong#123"))
        self.assertFalse(owner.must_change_password)
        self.assertEqual(StoreSettings.load().store_name, "Demo Homeopathic Store")
        self.assertEqual(ActivityLog.objects.filter(action="User added").count(), 1)

    def test_refuses_when_an_owner_exists(self):
        from django.core.management.base import CommandError

        self.run_command()
        with self.assertRaises(CommandError):
            self.run_command(username="owner2", email="two@example.com")

    def test_weak_password_and_mismatch_are_rejected(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            self.run_command(password="weakpass")  # no number, no symbol
        with self.assertRaises(CommandError):
            self.run_command(again="Different#456")
        self.assertFalse(User.objects.exists())

    def test_bad_phone_is_rejected(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            self.run_command(phone="12345")


class PasswordRuleTests(TestCase):
    def test_good_password_passes(self):
        validate_password("Shop@2026x")

    def test_short_password_fails(self):
        with self.assertRaises(ValidationError):
            validate_password("Ab1@")

    def test_password_without_number_fails(self):
        with self.assertRaises(ValidationError):
            validate_password("Shop@Store")

    def test_password_without_symbol_fails(self):
        with self.assertRaises(ValidationError):
            validate_password("Shop2026Store")
