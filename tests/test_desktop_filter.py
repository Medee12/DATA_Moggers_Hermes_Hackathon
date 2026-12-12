import unittest
from datetime import datetime, timezone

from core.demo import get_snapshot
from features.messages.desktop_filter import DesktopFilterState


class DesktopFilterTests(unittest.TestCase):
    def setUp(self):
        self.notifications = []
        self.webhooks = []
        self.state = DesktopFilterState(
            notify_fn=lambda title, body, urgent: self.notifications.append((title, body, urgent)) or True,
            webhook_fn=lambda url, title, body: self.webhooks.append((url, title, body)) or (True, "ok"),
        )

    def test_on_shift_message_notifies_immediately(self):
        # 15:20 UTC = 10:20 EST (Sam in New York is on shift).
        now = get_snapshot("overtime")
        result = self.state.submit_message("cluj", "new_york", "Quick API question", now)
        self.assertEqual(result["action"], "deliver_now")
        self.assertEqual(len(self.state.immediate()), 1)
        self.assertEqual(len(self.notifications), 1)
        self.assertFalse(self.notifications[0][2])

    def test_off_work_urgent_notifies_and_hits_webhook(self):
        self.state.webhook_url = "https://example.invalid/webhook"
        now = get_snapshot("overtime")  # 17:20 EET (Ana off work)

        result = self.state.submit_message("berlin", "cluj", "Gateway is down", now)
        self.assertEqual(result["action"], "ask_urgency")
        self.assertEqual(len(self.notifications), 0)

        self.state.confirm_off_hours(result["pending"], is_urgent=True)
        self.assertEqual(len(self.state.immediate()), 1)
        self.assertEqual(len(self.notifications), 1)
        self.assertTrue(self.notifications[0][2])
        self.assertEqual(len(self.webhooks), 1)

    def test_off_work_routine_queues_silently_until_next_work_window(self):
        now = get_snapshot("overtime")  # Wed 17:20 EET
        result = self.state.submit_message("berlin", "cluj", "Review tomorrow", now)
        self.state.confirm_off_hours(result["pending"], is_urgent=False)

        self.assertEqual(len(self.state.queued()), 1)
        self.assertEqual(len(self.notifications), 0)

        # Still before Thu 09:00 EET -> no notification.
        self.assertEqual(self.state.tick(now), [])
        self.assertEqual(len(self.notifications), 0)

        # Thu 09:00 EET (07:00 UTC) -> released with one notification; second tick is idempotent.
        morning = datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)
        released = self.state.tick(morning)
        self.assertEqual(len(released), 1)
        self.assertEqual(len(self.state.morning()), 1)
        self.assertEqual(len(self.state.queued()), 0)
        self.assertEqual(len(self.notifications), 1)
        self.assertIn("Morning Batch", self.notifications[0][0])

        self.assertEqual(self.state.tick(morning), [])
        self.assertEqual(len(self.notifications), 1)


if __name__ == "__main__":
    unittest.main()
