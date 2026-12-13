import os
import tempfile
import unittest

from app import app
from features.messages.store import MessageStore


class FactoryHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "messages.sqlite3")
        app.config.update(
            TESTING=True, MESSAGES_DB_PATH=self.db_path,
            PLANNER_DB_PATH=os.path.join(self.temp.name, "planner.sqlite3"),
        )
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})
        self.client.post("/demo/reset")

    def tearDown(self):
        for key in ("MESSAGES_DB_PATH", "PLANNER_DB_PATH", "TEST_TOASTS"):
            app.config.pop(key, None)
        app.config["TESTING"] = False
        self.temp.cleanup()

    def switch(self, account):
        self.client.post("/logout")
        self.client.post("/login", data={"account": account})

    def close_shift(self):
        self.client.get("/?scenario=planning&select_time=1")
        self.client.post("/shifts/clock-in")
        self.client.get("/?scenario=after_five&select_time=1")
        return self.client.post("/shifts/clock-out", follow_redirects=True).get_data(as_text=True)

    def send(self, recipient="new_york", day="2026-12-09", follow=False):
        return self.client.post(
            "/handoff/factory/send", data={"recipient": recipient, "report_date": day},
            follow_redirects=follow,
        )

    def test_requires_clock_out_review_and_valid_destination(self):
        self.client.get("/handoff")
        self.assertEqual(self.send().status_code, 400)
        shift_page = self.close_shift()
        self.assertIn("Open final report", shift_page)
        self.assertEqual(self.send().status_code, 400)
        report = self.client.get("/handoff").get_data(as_text=True)
        self.assertIn("Your final report is ready", report)
        self.assertEqual(self.send("cluj").status_code, 400)
        self.assertEqual(self.send("unknown").status_code, 400)
        self.assertEqual(self.send(day="2026-12-08").status_code, 400)
        self.assertEqual(MessageStore(self.db_path).factory_handoffs("cluj"), [])
        # A new active shift invalidates the previously reviewed report.
        self.client.post("/shifts/clock-in")
        self.assertEqual(self.send().status_code, 400)

    def test_sender_and_recipient_share_confirmation_without_private_metrics(self):
        self.close_shift()
        self.client.get("/handoff")
        sent = self.send(follow=True).get_data(as_text=True)
        self.assertIn("Handoff sent to New York", sent)
        self.assertIn("Awaiting acknowledgment", sent)
        self.assertEqual(self.send().status_code, 302)
        store = MessageStore(self.db_path)
        records = store.factory_handoffs("cluj")
        self.assertEqual(len(records), 1)
        self.assertEqual(len(store.list_messages(sender_key="cluj")), 1)
        handoff_id = records[0]["id"]
        ack_url = f"/handoff/factory/{handoff_id}/acknowledge"
        payload = records[0]["report"]
        self.assertEqual(set(payload), {"date", "tasks", "case"})
        self.assertEqual(payload["tasks"], ["Shipped idempotency keys for the checkout webhook handler (PR #412).",
                                            "Reviewed composite database index migration for billing_events."])
        body = store.list_messages(sender_key="cluj")[0]["body"]
        self.assertNotIn("overtime", body.lower())
        self.assertNotIn("work hours", body.lower())
        self.assertEqual(self.client.post(ack_url).status_code, 404)

        self.switch("berlin")
        self.assertNotIn("loose connector", self.client.get("/handoff").get_data(as_text=True))
        self.assertEqual(self.client.post(ack_url).status_code, 404)

        self.switch("new_york")
        received = self.client.get("/handoff").get_data(as_text=True)
        self.assertIn("loose connector", received)
        self.assertIn("10:05 EST", received)
        self.assertIn(ack_url, received)
        self.assertEqual(len(self.client.get("/messages/api/state").get_json()["inbox"]), 1)
        self.assertEqual(self.client.post(ack_url).status_code, 302)
        self.assertEqual(self.client.post(ack_url).status_code, 302)
        self.switch("cluj")
        self.assertIn("Acknowledged by Sam", self.client.get("/handoff").get_data(as_text=True))
        self.assertEqual(store.factory_handoffs("cluj")[0]["acknowledged_by"], "Sam")
        self.client.post("/demo/reset")
        self.assertEqual(store.factory_handoffs("cluj"), [])
        self.assertEqual(store.list_messages(), [])

    def test_off_duty_handoff_waits_for_recipient_clock_in(self):
        self.switch("new_york")
        self.close_shift()  # 17:05 New York = 23:05 Berlin.
        self.client.get("/handoff")
        page = self.send("berlin", follow=True).get_data(as_text=True)
        self.assertIn("Handoff queued for Berlin", page)
        store = MessageStore(self.db_path)
        record = store.factory_handoffs("new_york")[0]
        self.assertEqual(record["report"]["tasks"], ["Traced /v2/auth/token 502 spike in Datadog back to us-east-1 Redis failover.",
                          "Updated on-call runbook thresholds for synthetic API latency monitors."])
        self.assertEqual(record["status"], "held")
        ack_url = f"/handoff/factory/{record['id']}/acknowledge"
        self.switch("berlin")
        self.assertNotIn("loose connector", self.client.get("/handoff").get_data(as_text=True))
        self.assertEqual(self.client.get("/messages/api/state").get_json()["inbox"], [])
        self.assertEqual(self.client.post(ack_url).status_code, 404)
        self.client.get("/?scenario=morning&select_time=1")
        self.client.post("/shifts/clock-in")
        self.assertIn("loose connector", self.client.get("/handoff").get_data(as_text=True))
        self.assertEqual(store.factory_handoffs("berlin")[0]["status"], "digest")
        self.assertEqual(self.client.post(ack_url).status_code, 302)
        self.switch("new_york")
        self.assertIn("Acknowledged by Luca", self.client.get("/handoff").get_data(as_text=True))

    def test_berlin_can_send_using_its_own_final_report(self):
        self.switch("berlin")
        self.close_shift()
        self.client.get("/handoff")
        self.assertEqual(self.send("cluj").status_code, 302)
        record = MessageStore(self.db_path).factory_handoffs("berlin")[0]
        self.assertEqual(record["sent_at"], "2026-12-09T16:05:00+00:00")
        self.assertEqual(record["report"]["tasks"], ["Verified zero-downtime rollout on the EU Kubernetes ingress gateway.",
                          "Tuned Prometheus alert rules to eliminate noisy staging pages."])
        self.assertEqual(record["status"], "held")  # 18:05 in Cluj.

    def test_rewinding_before_clock_out_cannot_send_or_acknowledge(self):
        self.close_shift()
        self.client.get("/handoff")
        self.send()
        record = MessageStore(self.db_path).factory_handoffs("cluj")[0]
        self.client.get("/?scenario=planning&select_time=1")
        page = self.client.get("/handoff").get_data(as_text=True)
        self.assertNotIn("Your final report is ready", page)
        self.assertNotIn("Awaiting acknowledgment", page)
        self.assertEqual(self.send().status_code, 400)
        self.switch("new_york")
        self.assertEqual(self.client.post(f"/handoff/factory/{record['id']}/acknowledge").status_code, 404)

    def test_task_snapshot_stops_at_clock_out_and_messages_reset_clears_handoffs(self):
        self.switch("new_york")
        self.client.get("/?scenario=overlap&select_time=1")  # Between Sam's first and second completed tasks.
        self.client.post("/shifts/clock-in")
        self.client.post("/shifts/clock-out")
        self.client.get("/?scenario=after_five&select_time=1")
        self.client.get("/handoff")
        self.send("berlin")
        store = MessageStore(self.db_path)
        self.assertEqual(store.factory_handoffs("new_york")[0]["report"]["tasks"],
                         ["Traced /v2/auth/token 502 spike in Datadog back to us-east-1 Redis failover."])
        store.reset_messages()
        self.assertEqual(store.factory_handoffs("new_york"), [])
        self.assertIsNotNone(store.get_overtime("new_york", "2026-12-09"))


if __name__ == "__main__":
    unittest.main()
