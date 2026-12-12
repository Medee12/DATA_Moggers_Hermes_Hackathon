from contextlib import closing
import os
import sqlite3
import tempfile
import unittest

from app import app
from core.demo import get_snapshot
from features.messages.domain import evaluate_send, resolve_pending_send
from features.messages.seed_demo import seed_demo_data
from features.messages.store import MessageStore


class MessageDomainTests(unittest.TestCase):
    def test_clocked_in_delivers_immediately(self):
        now = get_snapshot("overlap")
        result = evaluate_send("berlin", "cluj", "Quick sync?", now, "m1", recipient_clocked_off=False)
        self.assertEqual(result["action"], "deliver_now")
        self.assertEqual(result["message"]["status"], "delivered")
        self.assertFalse(result["message"]["urgent"])

    def test_clocked_off_intercepts_and_resolves_standard_or_urgent(self):
        now = get_snapshot("overlap")
        result = evaluate_send("berlin", "cluj", "Check PR #42", now, "m2", recipient_clocked_off=True)
        self.assertEqual(result["action"], "ask_urgency")
        pending = result["pending"]
        self.assertEqual(
            pending["prompt_text"],
            "Ana is clocked off until Thu 10 Dec · 09:00 EET. "
            "Your message will be held out of their inbox until they clock in. "
            "Send as Standard (held until shift) or Mark as Urgent (deliver now)?",
        )

        standard = resolve_pending_send(pending, is_urgent=False)
        self.assertEqual(standard["status"], "held")
        self.assertFalse(standard["urgent"])

        urgent = resolve_pending_send(pending, is_urgent=True)
        self.assertEqual(urgent["status"], "delivered")
        self.assertTrue(urgent["urgent"])

    def test_rejects_empty_or_self_message(self):
        now = get_snapshot("overlap")
        with self.assertRaises(ValueError):
            evaluate_send("berlin", "cluj", "   ", now, "m3")
        with self.assertRaises(ValueError):
            evaluate_send("berlin", "berlin", "Note to self", now, "m4")


class MessageFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_messages.sqlite3")
        app.config["TESTING"] = True
        app.config["MESSAGES_DB_PATH"] = self.db_path
        app.config["TEST_TOASTS"] = []
        self.client = app.test_client()
        self.client.post("/login", data={"account": "berlin"})

    def tearDown(self):
        app.config.pop("MESSAGES_DB_PATH", None)
        app.config.pop("TEST_TOASTS", None)
        app.config["TESTING"] = False
        self.tmpdir.cleanup()

    def test_clocked_in_message_appears_immediately_and_fires_toast(self):
        resp = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"sender": "berlin", "recipient": "cluj", "body": "Ready for review?", "as": "berlin"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["action"], "delivered")

        # Toast fired once
        toasts = app.config["TEST_TOASTS"]
        self.assertEqual(len(toasts), 1)
        self.assertEqual(toasts[0]["title"], "New message from Luca")
        self.assertEqual(toasts[0]["message"], "Ready for review?")
        self.assertFalse(toasts[0]["urgent"])

        # Recipient tab polling immediately sees message in inbox
        ana_state = self.client.get("/messages/api/state?as=cluj&scenario=overlap").get_json()
        self.assertEqual(len(ana_state["inbox"]), 1)
        self.assertEqual(ana_state["inbox"][0]["body"], "Ready for review?")
        self.assertFalse(ana_state["inbox"][0]["urgent"])

    def test_clocked_off_standard_hidden_and_urgent_breaks_glass_then_digest_on_resume(self):
        # 1. Clock off Ana
        self.client.post("/messages/api/availability?scenario=overlap", json={"team_key": "cluj", "as": "cluj"})
        app.config["TEST_TOASTS"].clear()

        # 2. Luca tries to send a message -> intercepted with exact sender prompt
        intercept = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"sender": "berlin", "recipient": "cluj", "body": "Update docs when free", "as": "berlin"},
        ).get_json()
        self.assertEqual(intercept["action"], "ask_urgency")
        self.assertIn("Ana is clocked off until Thu 10 Dec · 09:00 EET.", intercept["pending"]["prompt_text"])
        self.assertIn("Send as Standard (held until shift) or Mark as Urgent (deliver now)?", intercept["pending"]["prompt_text"])
        self.assertEqual(app.config["TEST_TOASTS"], [])

        # 3. Luca chooses Standard (held until shift)
        held1 = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={
                "sender": "berlin",
                "recipient": "cluj",
                "body": "Update docs when free",
                "decision": "standard",
                "as": "berlin",
            },
        ).get_json()
        self.assertEqual(held1["action"], "held")

        # Send a second held message from Sam
        self.client.post(
            "/messages/api/send?scenario=overlap",
            json={
                "sender": "new_york",
                "recipient": "cluj",
                "body": "Notes for tomorrow standup",
                "decision": "standard",
                "as": "new_york",
            },
        )

        # Standard messages do NOT fire any toast and do NOT appear in Ana's inbox
        self.assertEqual(app.config["TEST_TOASTS"], [])
        store = MessageStore(self.db_path)
        self.assertEqual(len(store.list_messages(status="held")), 2)

        ana_state = self.client.get("/messages/api/state?as=cluj&scenario=overlap").get_json()
        self.assertEqual(ana_state["inbox"], [])
        self.assertEqual(ana_state["delivered_messages"], [])
        self.assertEqual(ana_state["digest_messages"], [])

        ana_html = self.client.get("/messages?as=cluj&scenario=overlap").get_data(as_text=True)
        self.assertNotIn("Update docs when free", ana_html)
        self.assertNotIn("Notes for tomorrow standup", ana_html)

        # 4. Break-Glass Urgent message bypasses hold, appears with URGENT badge, and fires toast
        urgent_res = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={
                "sender": "new_york",
                "recipient": "cluj",
                "body": "Prod DB lock detected",
                "decision": "urgent",
                "as": "new_york",
            },
        ).get_json()
        self.assertEqual(urgent_res["action"], "urgent_delivered")
        self.assertEqual(len(app.config["TEST_TOASTS"]), 1)
        self.assertTrue(app.config["TEST_TOASTS"][0]["urgent"])
        self.assertEqual(app.config["TEST_TOASTS"][0]["message"], "Prod DB lock detected")

        ana_state = self.client.get("/messages/api/state?as=cluj&scenario=overlap").get_json()
        self.assertEqual(len(ana_state["inbox"]), 1)
        self.assertEqual(ana_state["inbox"][0]["body"], "Prod DB lock detected")
        self.assertTrue(ana_state["inbox"][0]["urgent"])

        ana_html = self.client.get("/messages?as=cluj&scenario=overlap").get_data(as_text=True)
        self.assertIn("URGENT", ana_html)
        self.assertIn("Prod DB lock detected", ana_html)
        self.assertNotIn("Update docs when free", ana_html)

        # 5. Ana clicks Resume Shift / Clock In -> releases all 2 held messages as Morning Digest + 1 toast summary
        app.config["TEST_TOASTS"].clear()
        resumed = self.client.post(
            "/messages/api/availability?scenario=overlap",
            json={"team_key": "cluj", "as": "cluj"},
        ).get_json()
        self.assertEqual(resumed["released_count"], 2)
        self.assertFalse(resumed["clocked_off"])

        self.assertEqual(len(app.config["TEST_TOASTS"]), 1)
        self.assertEqual(
            app.config["TEST_TOASTS"][0]["message"],
            "You have 2 held messages from while you were clocked off",
        )

        digest = resumed["state"]["digest_messages"]
        self.assertEqual(len(digest), 2)
        bodies = {m["body"] for m in digest}
        self.assertEqual(bodies, {"Update docs when free", "Notes for tomorrow standup"})
        self.assertEqual(store.list_messages(status="held"), [])

    def test_html_form_fallback_and_session_shift_clocked_out_sync(self):
        with self.client.session_transaction() as sess:
            sess["account"] = "cluj"
            sess["shift_clocked_out"] = True

        prompt_page = self.client.post(
            "/messages/compose?scenario=overlap",
            data={"sender": "berlin", "recipient": "cluj", "body": "Check logs"},
            follow_redirects=True,
        )
        self.assertIn("Send as Standard (held until shift) or Mark as Urgent (deliver now)?", prompt_page.get_data(as_text=True))

        self.client.post(
            "/messages/compose/confirm?scenario=overlap",
            data={"decision": "standard"},
            follow_redirects=True,
        )
        store = MessageStore(self.db_path)
        self.assertEqual(len(store.list_messages(status="held")), 1)

        resumed_page = self.client.post(
            "/messages/availability?scenario=overlap",
            data={"team_key": "cluj"},
            follow_redirects=True,
        )
        html = resumed_page.get_data(as_text=True)
        self.assertIn("Morning Digest", html)
        self.assertIn("Check logs", html)
        self.assertEqual(len(app.config["TEST_TOASTS"]), 1)
        self.assertEqual(
            app.config["TEST_TOASTS"][0]["message"],
            "You have 1 held message from while you were clocked off",
        )

    def test_legacy_sqlite_statuses_migrate_cleanly(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE employee_status (
                        team_key TEXT PRIMARY KEY,
                        clocked_off INTEGER NOT NULL DEFAULT 0,
                        next_shift_iso TEXT NOT NULL DEFAULT '',
                        next_shift_label TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE messages (
                        id TEXT PRIMARY KEY,
                        sender_key TEXT NOT NULL,
                        sender_name TEXT NOT NULL,
                        recipient_key TEXT NOT NULL,
                        recipient_name TEXT NOT NULL,
                        recipient_city TEXT NOT NULL,
                        body TEXT NOT NULL,
                        status TEXT NOT NULL,
                        urgent INTEGER NOT NULL DEFAULT 0,
                        off_work INTEGER NOT NULL DEFAULT 0,
                        off_work_reason TEXT NOT NULL DEFAULT '',
                        next_window_label TEXT NOT NULL,
                        next_window_iso TEXT NOT NULL,
                        delivery_note TEXT NOT NULL,
                        webhook_status TEXT NOT NULL DEFAULT '',
                        pc_notified INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    );
                    INSERT INTO messages VALUES (
                        'old1', 'berlin', 'Luca', 'cluj', 'Ana', 'Cluj-Napoca',
                        'Legacy queued item', 'queued', 0, 1, '', 'Thu 10 Dec · 09:00 EET',
                        '2026-12-10T09:00:00+02:00', 'Held', '', 0, '2026-12-09T15:20:00+00:00'
                    );
                    """
                )

        store = MessageStore(self.db_path)
        held = store.list_messages(status="held")
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["body"], "Legacy queued item")
        self.assertEqual(store.list_inbox("cluj"), [])

    def test_seed_demo_populates_consistent_employees_and_messages(self):
        store = seed_demo_data(db_path=self.db_path)
        statuses = store.get_employee_statuses()
        self.assertEqual(list(statuses.keys()), ["cluj", "berlin", "new_york"])
        self.assertTrue(statuses["cluj"]["clocked_off"])
        self.assertEqual(statuses["berlin"]["name"], "Luca")
        self.assertEqual(statuses["new_york"]["name"], "Sam")
        self.assertEqual(len(store.list_messages(status="held")), 2)
        self.assertEqual(len(store.list_messages(status="delivered")), 1)


if __name__ == "__main__":
    unittest.main()
