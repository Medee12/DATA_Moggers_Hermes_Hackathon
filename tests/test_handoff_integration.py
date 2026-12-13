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
        self.assertEqual(self.client.post("/handoff/acknowledge/1?scenario=after_five").status_code, 302)
        self.assertEqual(self.client.post("/handoff/acknowledge/1?scenario=after_five").status_code, 302)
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
        self.assertIn("Overtime warning", page)
        self.assertIn("3 consecutive calendar days", page)
        self.assertIn("1 h 10 min", page)
        self.assertIn("2026-12-07", page)
        self.assertIn("Overtime history", page)
        self.assertIn("Routine messages held", page)
        self.assertIn("<strong>2</strong>", page)
        self.assertIn("Urgent messages delivered", page)
        self.assertIn("<strong>1</strong>", page)
        self.assertNotIn("Acknowledged by Luca", page)
        self.assertNotIn("Deployed payments-api v2.4.1", page)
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

    def test_warning_requires_three_recorded_or_example_days_and_respects_as_of_date(self):
        # Before today's overtime is recorded, only two example days are consecutive.
        page = self.client.get("/handoff?scenario=planning").get_data(as_text=True)
        self.assertNotIn("Overtime warning", page)
        self.assertIn("Overtime history", page)
        self.assertIn("Not recorded", page)

        # A recorded zero day breaks the streak, even with earlier examples.
        store = MessageStore(self.db_path)
        store.save_overtime("cluj", "2026-12-09", "2026-12-09T08:00:00+00:00", 0,
                            "2026-12-09T15:00:00+00:00")
        page = self.client.get("/handoff?scenario=after_five").get_data(as_text=True)
        self.assertNotIn("Overtime warning", page)
        self.assertIn("7 h 0 min", page)

    def test_company_reports_are_visible_only_to_the_recipient(self):
        # Team updates stay recipient-specific; Factory Test now requires a send.
        self.client.get("/?scenario=overlap&select_time=1")
        ana = self.client.get("/handoff?scenario=overlap").get_data(as_text=True)
        self.assertIn("Rotated TLS certificates", ana)
        self.assertNotIn("temperature sensor sent intermittent readings", ana)
        self.assertEqual(self.client.post("/handoff/acknowledge/3?scenario=overlap").status_code, 404)

        self.client.post("/logout?scenario=overlap")
        self.client.post("/login?scenario=overlap", data={"account": "berlin"})
        luca = self.client.get("/handoff?scenario=overlap").get_data(as_text=True)
        self.assertIn("Deployed payments-api v2.4.1", luca)
        self.assertNotIn("temperature sensor sent intermittent readings", luca)
        self.assertNotIn("Rotated TLS certificates", luca)

        self.client.post("/logout?scenario=overlap")
        self.client.post("/login?scenario=overlap", data={"account": "new_york"})
        sam = self.client.get("/handoff?scenario=overlap").get_data(as_text=True)
        self.assertNotIn("temperature sensor sent intermittent readings", sam)
        self.assertNotIn("Rotated TLS certificates", sam)
        self.assertEqual(self.client.post("/handoff/acknowledge/3?scenario=overlap").status_code, 404)

    def test_overtime_migration_keeps_previously_recorded_rows(self):
        import sqlite3
        from contextlib import closing
        old_path = os.path.join(self.temp.name, "old.sqlite3")
        with closing(sqlite3.connect(old_path)) as conn, conn:
            conn.execute(
                "CREATE TABLE shift_overtime (team_key TEXT, work_date TEXT, shift_id TEXT, "
                "minutes INTEGER, PRIMARY KEY (team_key, shift_id))"
            )
            conn.execute(
                "INSERT INTO shift_overtime VALUES (?, ?, ?, ?)",
                ("cluj", "2026-12-09", "2026-12-09T08:00:00+00:00", 12),
            )
        store = MessageStore(old_path)
        self.assertEqual(store.get_overtime("cluj", "2026-12-09"), 12)
        self.assertIsNone(store.overtime_history("cluj", "2026-12-09")[0]["clock_out_at"])

    def test_overtime_history_includes_zero_days_and_old_records(self):
        store = MessageStore(self.db_path)
        store.save_overtime("cluj", "2026-12-05", "old-shift", 0)
        store.save_overtime("cluj", "2026-12-06", "old-shift-two", 30)
        rows = store.overtime_history("cluj", "2026-12-09")
        self.assertEqual([(r["work_date"], r["minutes"]) for r in rows], [
            ("2026-12-06", 30), ("2026-12-05", 0),
        ])
        self.assertTrue(all(r["clock_out_at"] is None for r in rows))

    def test_real_time_chart_uses_recorded_hours_without_inventing_tasks(self):
        from datetime import datetime, timezone
        from unittest.mock import patch
        store = MessageStore(self.db_path)
        store.start_shift("cluj", "2030-01-01T08:00:00+00:00")
        store.save_overtime("cluj", "2030-01-01", "2030-01-01T08:00:00+00:00", 30,
                            "2030-01-01T16:30:00+00:00")
        with patch("features.handoff.get_snapshot", return_value=datetime(2030, 1, 1, 17, tzinfo=timezone.utc)):
            page = self.client.get("/handoff?scenario=real").get_data(as_text=True)
        self.assertIn("8 h 30 min", page)
        self.assertIn("Not available", page)
        self.assertNotIn("2026-12-07", page)

    def test_real_time_empty_digest(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        with patch("features.handoff.get_snapshot", return_value=datetime(2030, 1, 1, tzinfo=timezone.utc)):
            page = self.client.get("/handoff?scenario=real").get_data(as_text=True)
        self.assertIn("No reports sent to Cluj-Napoca in the last 24 hours", page)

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

        for account in ("new_york", "dublin"):
            self.client.post("/logout")
            self.client.post("/login", data={"account": account})
            page = self.client.get("/handoff?scenario=overlap").get_data(as_text=True)
            self.assertNotIn("Payments load test passed 3x peak traffic.", page)
            self.assertEqual(self.client.post("/handoff/acknowledge/1000?scenario=overlap").status_code, 404)
        self.assertNotIn("overtime", store.list_inbox("berlin")[0]["body"].lower())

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
