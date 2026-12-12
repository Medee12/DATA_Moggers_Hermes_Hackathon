import os
import tempfile
import unittest
from datetime import datetime, timezone

from core.demo import get_snapshot
from features.messages.desktop_filter import DesktopFilterState
from features.messages.store import MessageStore


class DesktopFilterTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "desktop.sqlite3")
        self.store = MessageStore(self.db_path)
        self.notifications = []
        self.webhooks = []
        self.state = DesktopFilterState(
            store=self.store,
            notify_fn=lambda title, body, urgent: self.notifications.append((title, body, urgent)) or True,
            webhook_fn=lambda url, title, body: self.webhooks.append((url, title, body)) or (True, "ok"),
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_on_shift_message_notifies_immediately(self):
        now = get_snapshot("overtime")  # 10:20 EST (Sam on shift)
        result = self.state.submit_message("cluj", "new_york", "Quick API question", now)
        self.assertEqual(result["action"], "deliver_now")
        self.assertEqual(len(self.state.immediate()), 1)
        self.assertEqual(len(self.notifications), 1)
        self.assertFalse(self.notifications[0][2])

        # Second flush does not re-notify already notified messages.
        self.assertEqual(self.state.flush_pc_notifications(), 0)

    def test_off_work_break_glass_notifies_pc_and_webhook(self):
        self.state.set_webhook_url("https://example.invalid/webhook")
        now = get_snapshot("overtime")  # 17:20 EET (Ana off work)

        result = self.state.submit_message("berlin", "cluj", "Gateway is down", now)
        self.assertEqual(result["action"], "ask_urgency")
        self.assertEqual(len(self.notifications), 0)
        self.assertEqual(len(self.webhooks), 0)

        self.state.confirm_off_hours(result["pending"], is_urgent=True)
        self.assertEqual(len(self.state.immediate()), 1)
        self.assertEqual(len(self.notifications), 1)
        self.assertTrue(self.notifications[0][2])
        self.assertIn("URGENT Break-Glass", self.notifications[0][0])
        self.assertEqual(len(self.webhooks), 1)

    def test_off_work_routine_queues_silently_until_shift_start(self):
        self.state.set_webhook_url("https://example.invalid/webhook")
        now = get_snapshot("overtime")  # Wed 17:20 EET
        result = self.state.submit_message("berlin", "cluj", "Review tomorrow", now)
        self.state.confirm_off_hours(result["pending"], is_urgent=False)

        self.assertEqual(len(self.state.queued()), 1)
        self.assertEqual(len(self.notifications), 0)
        self.assertEqual(len(self.webhooks), 0)

        # Before Thu 09:00 EET -> silenced.
        self.assertEqual(self.state.tick(now), [])
        self.assertEqual(len(self.notifications), 0)

        # Thu 09:00 EET (07:00 UTC) -> digest sent to PC + Teams webhook once.
        morning = datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)
        released = self.state.tick(morning)
        self.assertEqual(len(released), 1)
        self.assertEqual(len(self.state.morning()), 1)
        self.assertEqual(len(self.state.queued()), 0)
        self.assertEqual(len(self.notifications), 1)
        self.assertIn("Shift-Start Digest", self.notifications[0][0])
        self.assertEqual(len(self.webhooks), 1)

        # Repeated tick is idempotent.
        self.assertEqual(self.state.tick(morning), [])
        self.assertEqual(len(self.notifications), 1)
        self.assertEqual(len(self.webhooks), 1)

    def test_flask_web_clock_off_syncs_to_desktop_daemon_via_sqlite(self):
        # Simulate Flask clocking Sam off during active NY shift (10:20 EST).
        now = get_snapshot("overtime")
        self.store.set_clocked_off("new_york", True, reference_moment=now)

        result = self.state.submit_message("berlin", "new_york", "Ping while clocked off", now)
        self.assertEqual(result["action"], "ask_urgency")
        self.assertEqual(result["pending"]["off_work_reason"], "clocked off work in-app")
        self.state.confirm_off_hours(result["pending"], is_urgent=False)
        self.assertEqual(len(self.notifications), 0)

        # When Sam clocks back in, queued digest fires immediately.
        released = self.state.set_clocked_off("new_york", False, now=now)
        self.assertEqual(len(released), 1)
        self.assertEqual(len(self.notifications), 1)
        self.assertIn("Shift-Start Digest", self.notifications[0][0])


if __name__ == "__main__":
    unittest.main()
