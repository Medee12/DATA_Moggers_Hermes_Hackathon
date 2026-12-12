import os
import tempfile
import unittest

from app import app
from features.messages.store import MessageStore


class HandoffIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "messages.sqlite3")
        self.planner_path = os.path.join(self.temp.name, "planner.sqlite3")
        app.config.update(TESTING=True, MESSAGES_DB_PATH=self.db_path, PLANNER_DB_PATH=self.planner_path)
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})
        self.client.post("/demo/reset")

    def tearDown(self):
        app.config.pop("MESSAGES_DB_PATH", None)
        app.config.pop("PLANNER_DB_PATH", None)
        app.config.pop("TEST_TOASTS", None)
        app.config["TESTING"] = False
        self.temp.cleanup()

    def test_jury_flow_report_and_reset(self):
        self.client.post("/shifts/clock-in?scenario=planning")
        self.client.get("/?scenario=after_five&select_time=1")
        self.client.post("/shifts/simulate?scenario=after_five")
        self.client.post("/shifts/clock-out?scenario=after_five")
        self.client.post("/logout?scenario=after_five")
        self.client.post("/login?scenario=after_five", data={"account": "berlin"})

        for body, decision, action in (
            ("First update", "standard", "held"),
            ("Second update", "standard", "held"),
            ("Urgent issue", "urgent", "urgent_delivered"),
        ):
            response = self.client.post(
                "/messages/api/send?scenario=after_five",
                json={"recipient": "cluj", "body": body, "decision": decision},
            )
            self.assertEqual(response.get_json()["action"], action)

        # Acknowledgment is shared across profiles and repeated requests.
        self.assertEqual(self.client.post("/handoff/acknowledge/3?scenario=after_five").status_code, 302)
        self.assertEqual(self.client.post("/handoff/acknowledge/3?scenario=after_five").status_code, 302)
        self.assertEqual(self.client.post("/handoff/acknowledge/999?scenario=after_five").status_code, 404)
        self.client.post("/logout?scenario=after_five")
        self.client.post("/login?scenario=after_five", data={"account": "cluj"})
        self.client.get("/?scenario=morning&select_time=1")
        self.client.post("/shifts/clock-in?scenario=morning")

        page = self.client.get("/handoff?scenario=morning").get_data(as_text=True)
        self.assertIn("Wednesday, 09 December 2026", page)
        self.assertIn("<strong>5 min</strong>", page)
        self.assertIn("Shipped idempotency keys for the checkout webhook handler (PR #412).", page)
        self.assertIn("12:00–13:00", page)
        self.assertIn("Previous three workdays averaged 1.7 tasks per day", page)
        self.assertIn("+20%", page)
        self.assertIn("Routine messages held", page)
        self.assertIn("<strong>2</strong>", page)
        self.assertIn("Urgent messages delivered", page)
        self.assertIn("<strong>1</strong>", page)
        self.assertIn("Acknowledged by Luca", page)
        state = self.client.get("/messages/api/state?scenario=morning").get_json()
        self.assertEqual(len(state["digest_messages"]), 2)

        self.client.post("/demo/reset")
        store = MessageStore(self.db_path)
        self.assertIsNone(store.get_overtime("cluj", "2026-12-09"))
        self.assertEqual(store.handoff_acknowledgments(), {})
        page = self.client.get("/handoff?scenario=planning").get_data(as_text=True)
        self.assertIn("Not recorded", page)

    def test_clock_out_after_switching_profiles_preserves_actual_clock_in(self):
        self.client.post("/shifts/clock-in?scenario=planning")
        self.client.post("/logout?scenario=planning")
        self.client.post("/login?scenario=planning", data={"account": "berlin"})
        self.client.post("/logout?scenario=planning")
        self.client.post("/login?scenario=planning", data={"account": "cluj"})
        self.client.post("/shifts/clock-out?scenario=after_five")
        self.assertEqual(MessageStore(self.db_path).get_overtime("cluj", "2026-12-09"), 5)

    def test_report_sums_distinct_shifts_and_ignores_duplicate_saves(self):
        store = MessageStore(self.db_path)
        store.start_shift("cluj", "2026-12-09T08:00:00+00:00")
        store.save_overtime("cluj", "2026-12-09", "2026-12-09T08:00:00+00:00", 5)
        store.save_overtime("cluj", "2026-12-09", "2026-12-09T08:00:00+00:00", 5)
        store.start_shift("cluj", "2026-12-09T15:15:00+00:00")
        store.save_overtime("cluj", "2026-12-09", "2026-12-09T15:15:00+00:00", 3)
        self.assertEqual(store.get_overtime("cluj", "2026-12-09"), 8)
        store.reset_messages()
        self.assertEqual(store.get_overtime("cluj", "2026-12-09"), 8)

    def test_digest_filters_exact_24_hour_boundary(self):
        from datetime import datetime, timedelta, timezone
        from features.handoff.domain import get_digest
        stamp = datetime(2026, 12, 8, 16, 45, tzinfo=timezone.utc)
        self.assertIn(1, [item["id"] for item in get_digest(stamp + timedelta(hours=24))])
        self.assertNotIn(1, [item["id"] for item in get_digest(stamp + timedelta(hours=24, seconds=1))])

    def test_real_time_empty_digest(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        with patch("features.handoff.get_snapshot", return_value=datetime(2030, 1, 1, tzinfo=timezone.utc)):
            page = self.client.get("/handoff?scenario=real").get_data(as_text=True)
        self.assertIn("No updates in the last 24 hours", page)

    def test_send_handoff_and_report_to_selected_countries_respects_holidays_and_ack(self):
        # Switch to Thursday, 26 Nov 2026 (US Thanksgiving: Sam in NY is off; Luca in Berlin is on shift).
        self.client.get("/?date=2026-11-26&scenario=overlap&select_time=1")

        resp = self.client.post(
            "/handoff/send?scenario=overlap",
            data={
                "recipients": ["berlin", "new_york"],
                "fact": "Payments load test passed 3x peak traffic.",
                "next_action": "Watch checkout latency after US market open.",
                "include_report": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Luca (Berlin: delivered now)", html)
        self.assertIn("Sam (New York: held until Fri 27 Nov · 09:00 EST — Thanksgiving Day (United States))", html)
        self.assertIn("Payments load test passed 3x peak traffic.", html)
        self.assertIn("Daily report (Thu 26 Nov): 1 task completed", html)
        self.assertIn("Luca · Berlin", html)
        self.assertIn("Sam · New York", html)

        # Verify Messages delivery: delivered to Luca immediately, held for Sam on Thanksgiving.
        store = MessageStore(self.db_path)
        self.assertEqual(len(store.list_inbox("berlin")), 1)
        self.assertIn("[Handoff & Report] Payments load test passed 3x peak traffic.", store.list_inbox("berlin")[0]["body"])
        self.assertEqual(store.list_inbox("new_york"), [])
        self.assertEqual(len(store.list_messages(status="held", recipient_key="new_york")), 1)

        # Luca logs in and acknowledges Ana's shared handoff (id=1000).
        self.client.post("/logout")
        self.client.post("/login", data={"account": "berlin"})
        ack_resp = self.client.post("/handoff/acknowledge/1000?scenario=overlap", follow_redirects=True)
        self.assertEqual(ack_resp.status_code, 200)
        self.assertIn("Acknowledged by Luca", ack_resp.get_data(as_text=True))

        # Demo reset clears shared handoffs too.
        self.client.post("/demo/reset")
        self.assertEqual(store.list_shared_handoffs(), [])


if __name__ == "__main__":
    unittest.main()
