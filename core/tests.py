from datetime import date

from django.test import TestCase

from accounts.models import User

from .activity import log_activity
from .models import ActivityLog, StoreSettings
from .utils import end_of_month


class EndOfMonthTests(TestCase):
    def test_strings_and_dates(self):
        self.assertEqual(end_of_month("2027-02"), date(2027, 2, 28))
        self.assertEqual(end_of_month("2028-02"), date(2028, 2, 29))  # leap year
        self.assertEqual(end_of_month(date(2026, 12, 3)), date(2026, 12, 31))
        self.assertEqual(end_of_month("2026-04-10"), date(2026, 4, 30))


class StoreSettingsTests(TestCase):
    def test_load_creates_one_row_with_defaults(self):
        s = StoreSettings.load()
        self.assertEqual((s.expiry_alert_days, s.bill_paper_size, s.theme), (30, "A5", "teal"))

    def test_only_one_row_can_exist(self):
        StoreSettings.objects.create(store_name="First")
        StoreSettings.objects.create(store_name="Second")  # overwrites the same row
        self.assertEqual(StoreSettings.objects.count(), 1)
        self.assertEqual(StoreSettings.load().store_name, "Second")


class ActivityLogTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="staff1", name="Staff1", email="m@example.com", phone="0000000001", password="Strong#123"
        )

    def test_log_keeps_user_snapshot(self):
        entry = log_activity(self.user, ActivityLog.Action.BILL_CREATED, "Bill #1001")
        self.assertEqual((entry.user_name, entry.role, entry.kind), ("Staff1", "receptionist", "tl"))

    def test_system_entry_without_user(self):
        entry = log_activity(None, ActivityLog.Action.HISTORY_DELETED, "Old bills")
        self.assertEqual(entry.user_name, "System")

    def test_unknown_action_is_rejected(self):
        with self.assertRaises(ValueError):
            log_activity(self.user, "Made up action")

    def test_every_action_has_a_colour(self):
        self.assertEqual(set(ActivityLog.KINDS), set(ActivityLog.Action.values))

    def test_entries_cannot_be_edited_or_deleted_one_by_one(self):
        entry = log_activity(self.user, ActivityLog.Action.LOGGED_IN)
        entry.detail = "changed"
        with self.assertRaises(TypeError):
            entry.save()
        with self.assertRaises(TypeError):
            entry.delete()
        with self.assertRaises(TypeError):
            ActivityLog.objects.update(detail="changed")

    def test_history_delete_by_queryset_still_works(self):
        log_activity(self.user, ActivityLog.Action.LOGGED_IN)
        ActivityLog.objects.all().delete()  # used only by the Owner's Delete history
        self.assertEqual(ActivityLog.objects.count(), 0)
