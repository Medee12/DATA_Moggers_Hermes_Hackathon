import unittest
from datetime import datetime, timezone

from app import app
from core.demo import HOME, TEAMS, get_snapshot
from features.messages.domain import (
    evaluate_teams_send,
    next_shift_start,
    release_custom_morning_messages,
    release_morning_batch,
    resolve_pending_teams,
    send_fixture,
    summarize_statuses,
)


class MessageDomainTests(unittest.TestCase):
    def test_after_hours_fixtures_queue_routine_and_deliver_urgent(self):
        after_shift = get_snapshot("overtime")
        statuses = {}
        statuses = send_fixture(statuses, "email", after_shift)
        statuses = send_fixture(statuses, "teams", after_shift)
        statuses = send_fixture(statuses, "urgent", after_shift)

        self.assertEqual(statuses, {
            "email": "queued",
            "teams": "queued",
            "urgent": "immediate",
        })

        # Repeated send and release actions remain idempotent.
        statuses = send_fixture(statuses, "email", after_shift)
        released = release_morning_batch(statuses)
        released_again = release_morning_batch(released)
        self.assertEqual(released_again, {
            "email": "morning",
            "teams": "morning",
            "urgent": "immediate",
        })

        summary = summarize_statuses(released_again)
        self.assertEqual(summary["avoided_count"], 2)
        self.assertEqual(summary["immediate_count"], 1)

    def test_teams_filter_prompts_only_when_receiver_is_off_work(self):
        # 15:20 UTC = 17:20 EET (Ana off work), 10:20 EST (Sam on shift).
        now = get_snapshot("overtime")

        on_shift_result = evaluate_teams_send("cluj", "new_york", "Quick sync?", now, "m1")
        self.assertEqual(on_shift_result["action"], "deliver_now")
        self.assertEqual(on_shift_result["message"]["status"], "immediate")

        off_work_result = evaluate_teams_send("berlin", "cluj", "Check PR #42", now, "m2")
        self.assertEqual(off_work_result["action"], "ask_urgency")
        pending = off_work_result["pending"]
        self.assertEqual(pending["next_window_label"], "Thu 10 Dec · 09:00 EET")

        urgent_msg = resolve_pending_teams(pending, is_urgent=True)
        self.assertEqual(urgent_msg["status"], "immediate")
        self.assertTrue(urgent_msg["urgent"])

        routine_msg = resolve_pending_teams(pending, is_urgent=False)
        self.assertEqual(routine_msg["status"], "queued")
        self.assertFalse(routine_msg["urgent"])

        # Before next work window: stays queued. At 09:00 EET (07:00 UTC): releases once.
        still_waiting = release_custom_morning_messages([routine_msg], now=now)
        self.assertEqual(still_waiting[0]["status"], "queued")

        morning = next_shift_start(HOME, now)
        self.assertEqual(morning, datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc))
        delivered = release_custom_morning_messages(still_waiting, now=morning)
        self.assertEqual(delivered[0]["status"], "morning")

    def test_empty_teams_message_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_teams_send("berlin", "cluj", "   ", get_snapshot("overtime"), "m3")


class MessageRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def test_guided_fixture_send_and_idempotent_next_workday(self):
        for fid in ("email", "teams", "urgent"):
            resp = self.client.post(f"/messages/send/{fid}?scenario=overtime", follow_redirects=False)
            self.assertEqual(resp.status_code, 302)

        with self.client.session_transaction() as sess:
            self.assertEqual(sess["message_status"], {
                "email": "queued",
                "teams": "queued",
                "urgent": "immediate",
            })

        # Click Next workday twice; items appear once in the morning inbox.
        self.client.post("/messages/next-workday?scenario=overtime")
        page = self.client.post("/messages/next-workday?scenario=overtime", follow_redirects=True)
        html = page.get_data(as_text=True)

        with self.client.session_transaction() as sess:
            self.assertEqual(sess["demo_phase"], "morning")
            self.assertEqual(sess["message_status"], {
                "email": "morning",
                "teams": "morning",
                "urgent": "immediate",
            })

        self.assertEqual(html.count("Arrived Thu 10 Dec · 09:00 EET"), 2)
        self.assertIn("2 routine interruptions avoided · 1 urgent alert delivered", html)

    def test_interactive_teams_off_work_urgency_and_routine_flow(self):
        # 1. Routine Teams message while Ana is off work -> asks urgency first.
        prompt_page = self.client.post(
            "/messages/compose?scenario=overtime",
            data={"sender": "berlin", "recipient": "cluj", "body": "Review notes tomorrow"},
            follow_redirects=True,
        )
        prompt_html = prompt_page.get_data(as_text=True)
        self.assertIn("Ana is off work", prompt_html)
        self.assertIn("Is this message urgent?", prompt_html)

        # Sender marks it routine -> queued until Thu 09:00 EET.
        queued_page = self.client.post(
            "/messages/compose/confirm?scenario=overtime",
            data={"decision": "routine"},
            follow_redirects=True,
        )
        queued_html = queued_page.get_data(as_text=True)
        self.assertIn("Held until Thu 10 Dec · 09:00 EET", queued_html)
        self.assertIn("No immediate interruptions received.", queued_html)
        self.assertNotIn("Urgent override —", queued_html)

        # 2. Urgent Teams message while Ana is off work -> sender confirms urgent -> delivered immediately.
        self.client.post(
            "/messages/compose?scenario=overtime",
            data={"sender": "new_york", "recipient": "cluj", "body": "Prod DB lock detected"},
        )
        urgent_page = self.client.post(
            "/messages/compose/confirm?scenario=overtime",
            data={"decision": "urgent"},
            follow_redirects=True,
        )
        urgent_html = urgent_page.get_data(as_text=True)
        self.assertIn("Urgent override", urgent_html)
        self.assertIn("Prod DB lock detected", urgent_html)

        # 3. Advance to next workday -> queued routine Teams message arrives in morning inbox.
        morning_page = self.client.post("/messages/next-workday?scenario=overtime", follow_redirects=True)
        morning_html = morning_page.get_data(as_text=True)
        self.assertIn("Delivered at start of work window (Thu 10 Dec · 09:00 EET).", morning_html)
        self.assertIn("Review notes tomorrow", morning_html)

    def test_interactive_teams_on_shift_delivers_without_prompt(self):
        # At overtime (15:20 UTC), Sam in New York is at 10:20 EST (on shift).
        page = self.client.post(
            "/messages/compose?scenario=overtime",
            data={"sender": "cluj", "recipient": "new_york", "body": "Can you merge the API fix?"},
            follow_redirects=True,
        )
        html = page.get_data(as_text=True)
        self.assertNotIn("Is this message urgent?", html)
        self.assertIn("Delivered immediately — Sam is on shift", html)


if __name__ == "__main__":
    unittest.main()
