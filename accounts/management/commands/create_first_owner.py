"""Create the first Owner account from the terminal.

Usage:  python manage.py create_first_owner

It asks for every detail (nothing is hard-coded, the password is typed hidden).
It refuses to run if an Owner already exists, so it cannot be used to add a second
Owner by accident (the Owner adds other users inside the app).
"""
from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from core.activity import log_activity
from core.models import ActivityLog, StoreSettings


class Command(BaseCommand):
    help = "Create the first Owner account (asks for details in the terminal)."

    def add_arguments(self, parser):
        # Optional: skip the questions you already know. The password is always asked hidden.
        for field in ("name", "username", "email", "phone", "store-name"):
            parser.add_argument(f"--{field}", default=None)

    def ask(self, label, given):
        return (given or input(f"{label}: ")).strip()

    def handle(self, *args, **options):
        if User.objects.filter(role=User.Role.OWNER).exists():
            raise CommandError("An Owner already exists. Add other users from inside the app.")

        name = self.ask("Owner's full name", options["name"])
        username = self.ask("Username (lowercase letters, numbers, . _)", options["username"])
        email = self.ask("Email", options["email"])
        phone = self.ask("Phone (10 digits)", options["phone"])
        store_name = self.ask("Store name", options["store_name"])

        user = User(username=username, name=name, email=email, phone=phone, role=User.Role.OWNER)
        password = getpass("Password: ")
        if password != getpass("Password (again): "):
            raise CommandError("The two passwords do not match.")

        # Run all the normal rules: field checks, unique username/email, password rules.
        try:
            user.full_clean(exclude=["password"])
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages))

        with transaction.atomic():
            user.set_password(password)
            user.must_change_password = False  # the Owner chose this password themselves
            user.save()
            store = StoreSettings.load()
            if store_name:
                store.store_name = store_name
            store.owner_name = name
            store.save()
            log_activity(user, ActivityLog.Action.USER_ADDED, f"First Owner account created for {name}")

        self.stdout.write(self.style.SUCCESS(f"Owner '{user.username}' created. You can log in now."))
