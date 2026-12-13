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

    def _client_for(self, account: str):
        client = app.test_client()
        client.post("/login", data={"account": account})
        return client

    def tearDown(self):
        app.config.pop("MESSAGES_DB_PATH", None)
        app.config.pop("TEST_TOASTS", None)
        app.config["TESTING"] = False
        self.tmpdir.cleanup()

    def test_clocked_in_message_appears_immediately_and_fires_toast(self):
        resp = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"sender": "berlin", "recipient": "cluj", "body": "Ready for review?"},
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

        # Recipient logged in as Ana immediately sees unread message in Ana's inbox
        ana_client = self._client_for("cluj")
        ana_state = ana_client.get("/messages/api/state?scenario=overlap").get_json()
        self.assertEqual(ana_state["viewer"]["key"], "cluj")
        self.assertEqual(len(ana_state["inbox"]), 1)
        self.assertEqual(ana_state["inbox"][0]["body"], "Ready for review?")
        self.assertFalse(ana_state["inbox"][0]["urgent"])
        self.assertFalse(ana_state["inbox"][0]["is_read"])
        self.assertEqual(ana_state["unread_count"], 1)

    def test_logged_in_user_isolation_blocks_other_inbox_and_spoofed_sender(self):
        # Luca sends a message to Sam
        self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"recipient": "new_york", "body": "For Sam only"},
        )

        # Log in as Ana
        ana_client = self._client_for("cluj")

        # Attempting to pass ?as=new_york or ?as=berlin still shows only Ana's inbox
        for target in ("new_york", "berlin"):
            state = ana_client.get(f"/messages/api/state?as={target}&scenario=overlap").get_json()
            self.assertEqual(state["viewer"]["key"], "cluj")
            self.assertEqual(state["inbox"], [])
            html = ana_client.get(f"/messages?as={target}&scenario=overlap").get_data(as_text=True)
            self.assertIn("Ana’s Inbox", html)
            self.assertNotIn("For Sam only", html)
            self.assertNotIn("View mailbox as", html)

        # Composer locks sender to Ana and excludes Ana from recipient dropdown
        ana_html = ana_client.get("/messages?scenario=overlap").get_data(as_text=True)
        self.assertIn("Signed in as Ana · Cluj-Napoca", ana_html)
        self.assertIn('value="Ana · Cluj-Napoca" readonly', ana_html)
        self.assertNotIn('<select id="sender"', ana_html)
        self.assertNotIn('class="availability-form"', ana_html)
        self.assertNotIn(">Clock Off<", ana_html)
        self.assertNotIn(">Resume Shift / Clock In<", ana_html)

        # Spoofing sender="berlin" via API or HTML form is rejected
        bad_api = ana_client.post(
            "/messages/api/send?scenario=overlap",
            json={"sender": "berlin", "recipient": "new_york", "body": "Spoof attempt"},
        )
        self.assertEqual(bad_api.status_code, 403)
        self.assertFalse(bad_api.get_json()["ok"])

        bad_form = ana_client.post(
            "/messages/compose?scenario=overlap",
            data={"sender": "berlin", "recipient": "new_york", "body": "Spoof form"},
            follow_redirects=True,
        )
        self.assertIn("You can only send messages as Ana.", bad_form.get_data(as_text=True))
        store = MessageStore(self.db_path)
        self.assertEqual(store.list_sent("berlin")[0]["body"], "For Sam only")
        self.assertEqual(len(store.list_sent("berlin")), 1)

    def test_clocked_off_standard_hidden_and_urgent_breaks_glass_then_digest_on_resume(self):
        ana_client = self._client_for("cluj")
        sam_client = self._client_for("new_york")

        # 1. Clock off Ana
        ana_client.post("/messages/api/availability?scenario=overlap", json={"team_key": "cluj"})
        app.config["TEST_TOASTS"].clear()

        # 2. Luca tries to send a message -> intercepted with exact sender prompt
        intercept = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"recipient": "cluj", "body": "Update docs when free"},
        ).get_json()
        self.assertEqual(intercept["action"], "ask_urgency")
        self.assertIn("Ana is clocked off until Thu 10 Dec · 09:00 EET.", intercept["pending"]["prompt_text"])
        self.assertIn("Send as Standard (held until shift) or Mark as Urgent (deliver now)?", intercept["pending"]["prompt_text"])
        self.assertEqual(app.config["TEST_TOASTS"], [])

        # 3. Luca chooses Standard (held until shift)
        held1 = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={
                "recipient": "cluj",
                "body": "Update docs when free",
                "decision": "standard",
            },
        ).get_json()
        self.assertEqual(held1["action"], "held")

        # Send a second held message from Sam (logged in as Sam)
        sam_client.post(
            "/messages/api/send?scenario=overlap",
            json={
                "recipient": "cluj",
                "body": "Notes for tomorrow standup",
                "decision": "standard",
            },
        )

        # Standard messages do NOT fire any toast and do NOT appear in Ana's inbox
        self.assertEqual(app.config["TEST_TOASTS"], [])
        store = MessageStore(self.db_path)
        self.assertEqual(len(store.list_messages(status="held")), 2)

        ana_state = ana_client.get("/messages/api/state?scenario=overlap").get_json()
        self.assertEqual(ana_state["inbox"], [])
        self.assertEqual(ana_state["delivered_messages"], [])
        self.assertEqual(ana_state["digest_messages"], [])

        ana_html = ana_client.get("/messages?scenario=overlap").get_data(as_text=True)
        self.assertNotIn("Update docs when free", ana_html)
        self.assertNotIn("Notes for tomorrow standup", ana_html)

        # 4. Break-Glass Urgent message bypasses hold, appears with URGENT badge, and fires toast
        urgent_res = sam_client.post(
            "/messages/api/send?scenario=overlap",
            json={
                "recipient": "cluj",
                "body": "Prod DB lock detected",
                "decision": "urgent",
            },
        ).get_json()
        self.assertEqual(urgent_res["action"], "urgent_delivered")
        self.assertEqual(len(app.config["TEST_TOASTS"]), 1)
        self.assertTrue(app.config["TEST_TOASTS"][0]["urgent"])
        self.assertEqual(app.config["TEST_TOASTS"][0]["message"], "Prod DB lock detected")

        ana_state = ana_client.get("/messages/api/state?scenario=overlap").get_json()
        self.assertEqual(len(ana_state["inbox"]), 1)
        self.assertEqual(ana_state["inbox"][0]["body"], "Prod DB lock detected")
        self.assertTrue(ana_state["inbox"][0]["urgent"])

        ana_html = ana_client.get("/messages?scenario=overlap").get_data(as_text=True)
        self.assertIn("URGENT", ana_html)
        self.assertIn("Prod DB lock detected", ana_html)
        self.assertNotIn("Update docs when free", ana_html)

        # 5. Ana clicks Resume Shift / Clock In -> releases all 2 held messages as Morning Digest + 1 toast summary
        app.config["TEST_TOASTS"].clear()
        resumed = ana_client.post(
            "/messages/api/availability?scenario=overlap",
            json={"team_key": "cluj"},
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
        self.assertTrue(all(not m["is_read"] for m in digest))
        self.assertEqual(resumed["state"]["unread_count"], 3)
        self.assertEqual(store.list_messages(status="held"), [])

    def test_inbox_mark_read_unread_and_delete_for_api_and_html_forms(self):
        ana_client = self._client_for("cluj")

        # Luca sends two messages to Ana
        send1 = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"recipient": "cluj", "body": "First ping"},
        ).get_json()
        send2 = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"recipient": "cluj", "body": "Second ping"},
        ).get_json()
        msg1_id = send1["message"]["id"]
        msg2_id = send2["message"]["id"]

        # Both start unread in Ana's inbox
        state = ana_client.get("/messages/api/state?scenario=overlap").get_json()
        self.assertEqual(state["unread_count"], 2)
        self.assertTrue(all(not m["is_read"] for m in state["inbox"]))

        # Luca cannot mark or delete Ana's inbox message
        self.assertEqual(
            self.client.post(f"/messages/api/inbox/{msg1_id}/read", json={"is_read": True}).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(f"/messages/api/inbox/{msg1_id}/delete", json={}).status_code,
            404,
        )

        # Ana marks msg1 as read via API
        read_res = ana_client.post(
            f"/messages/api/inbox/{msg1_id}/read?scenario=overlap",
            json={"is_read": True},
        )
        self.assertEqual(read_res.status_code, 200)
        read_data = read_res.get_json()
        self.assertTrue(read_data["message"]["is_read"])
        self.assertEqual(read_data["state"]["unread_count"], 1)

        ana_html = ana_client.get("/messages?scenario=overlap").get_data(as_text=True)
        self.assertIn("1 unread", ana_html)
        self.assertIn("Mark as unread", ana_html)
        self.assertIn("Mark as read", ana_html)

        # Ana marks msg1 back as unread via HTML form fallback
        unread_page = ana_client.post(
            f"/messages/inbox/{msg1_id}/read?scenario=overlap",
            data={"is_read": "false"},
            follow_redirects=True,
        )
        self.assertEqual(unread_page.status_code, 200)
        self.assertIn("2 unread", unread_page.get_data(as_text=True))

        # Ana deletes msg1 via API and msg2 via HTML form fallback
        del_res = ana_client.post(f"/messages/api/inbox/{msg1_id}/delete?scenario=overlap", json={})
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(len(del_res.get_json()["state"]["inbox"]), 1)
        self.assertEqual(del_res.get_json()["state"]["unread_count"], 1)

        del_page = ana_client.post(
            f"/messages/inbox/{msg2_id}/delete?scenario=overlap",
            follow_redirects=True,
        )
        self.assertEqual(del_page.status_code, 200)
        del_html = del_page.get_data(as_text=True)
        self.assertIn("0 unread", del_html)
        self.assertIn("No messages in Ana’s inbox.", del_html)
        self.assertNotIn("First ping", del_html)
        self.assertNotIn("Second ping", del_html)

        # Luca's outbox still keeps his sent history
        luca_state = self.client.get("/messages/api/state?scenario=overlap").get_json()
        self.assertEqual(len(luca_state["sent"]), 2)

    def test_html_form_fallback_and_session_shift_clocked_out_sync(self):
        ana_client = self._client_for("cluj")
        with ana_client.session_transaction() as sess:
            sess["shift_clocked_out"] = True

        # Visiting Ana's messages page syncs shift_clocked_out into SQLite
        ana_client.get("/messages?scenario=overlap")

        # Luca submits the HTML compose form to Ana while Ana is clocked off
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

        resumed_page = ana_client.post(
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

    def test_legacy_london_roster_migrates_to_berlin_and_sam(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE employee_status (
                        team_key TEXT PRIMARY KEY,
                        display_name TEXT NOT NULL DEFAULT '',
                        city TEXT NOT NULL DEFAULT '',
                        zone TEXT NOT NULL DEFAULT '',
                        start_hour INTEGER NOT NULL DEFAULT 9,
                        end_hour INTEGER NOT NULL DEFAULT 17,
                        clocked_off INTEGER NOT NULL DEFAULT 0,
                        clocked_in_override INTEGER NOT NULL DEFAULT 0,
                        next_shift_iso TEXT NOT NULL DEFAULT '',
                        next_shift_label TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL
                    );
                    INSERT INTO employee_status VALUES
                        ('cluj', 'Ana', 'Cluj-Napoca', 'Europe/Bucharest', 9, 17, 0, 0, '', '', '2026-12-09T14:30:00+00:00'),
                        ('london', 'Alex', 'London', 'Europe/London', 9, 17, 0, 0, '', '', '2026-12-09T14:30:00+00:00'),
                        ('new_york', 'Maya', 'New York', 'America/New_York', 9, 17, 0, 0, '', '', '2026-12-09T14:30:00+00:00');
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
                        next_window_label TEXT NOT NULL,
                        next_window_iso TEXT NOT NULL,
                        delivery_note TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    INSERT INTO messages VALUES (
                        'm1', 'london', 'Alex', 'cluj', 'Ana', 'Cluj-Napoca',
                        'Old london ping', 'delivered', 0, 0, 'Thu 10 Dec · 09:00 EET',
                        '2026-12-10T09:00:00+02:00', 'Delivered', '2026-12-09T14:30:00+00:00'
                    );
                    """
                )

        store = MessageStore(self.db_path)
        names = store.get_team_names()
        self.assertEqual(
            names,
            {
                "cluj": "Ana",
                "berlin": "Luca",
                "new_york": "Sam",
                "cluj_radu": "Radu",
                "dublin": "Nora",
                "amsterdam": "Daan",
                "sao_paulo": "Mateo",
                "toronto": "Priya",
            },
        )
        inbox = store.list_inbox("cluj")
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["sender_key"], "berlin")
        self.assertEqual(inbox[0]["sender_name"], "Luca")

        # Luca can now log in and see his own mailbox & send to Ana
        resp = self.client.post(
            "/messages/api/send?scenario=overlap",
            json={"recipient": "cluj", "body": "Works after migration"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["state"]["viewer"]["key"], "berlin")

    def test_seed_demo_populates_consistent_employees_and_messages(self):
        store = seed_demo_data(db_path=self.db_path)
        statuses = store.get_employee_statuses()
        self.assertEqual(
            list(statuses.keys()),
            ["cluj", "berlin", "new_york", "cluj_radu", "dublin", "amsterdam", "sao_paulo", "toronto"],
        )
        self.assertTrue(statuses["cluj"]["clocked_off"])
        self.assertEqual(statuses["berlin"]["name"], "Luca")
        self.assertEqual(statuses["new_york"]["name"], "Sam")
        self.assertEqual(len(store.list_messages(status="held")), 2)
        self.assertEqual(len(store.list_messages(status="delivered")), 1)


if __name__ == "__main__":
    unittest.main()
