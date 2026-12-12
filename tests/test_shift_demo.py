import os
import tempfile
import unittest
from datetime import datetime, timezone

from app import app
from core.demo import HOME
from features.messages.store import MessageStore
from features.shifts.domain import (
    SESSION_ACTIVE_MINUTES,
    SESSION_CLOCKED_OUT,
    SESSION_DEMO_PHASE,
    SESSION_OVERTIME_MINUTES,
    apply_activity_to_state,
    apply_clock_in_to_state,
    apply_clock_out_to_state,
    build_after_shift_interval,
    compute_overtime_minutes,
    resolve_shift_moment,
)


class ShiftDomainTests(unittest.TestCase):
    def test_before_clock_out_overtime_is_zero(self):
        after_five = resolve_shift_moment("overlap", "after_five")
        interval = build_after_shift_interval(HOME, after_five)
        self.assertEqual(interval.minutes, 5)
        self.assertEqual(interval.start.strftime("%H:%M"), "17:00")
        self.assertEqual(interval.end.strftime("%H:%M"), "17:05")
        self.assertEqual(compute_overtime_minutes(interval.start, after_five, clocked_out=False), 0)

    def test_simulation_and_clock_in_out_are_idempotent(self):
        state = {}
        after_five = resolve_shift_moment("overlap", "after_five")

        # A shift begins only when the user clocks in.
        clock_in = resolve_shift_moment("planning")
        self.assertTrue(apply_clock_in_to_state(state, HOME, clock_in))
        self.assertFalse(apply_clock_in_to_state(state, HOME, clock_in))

        first = apply_activity_to_state(state, HOME, moment=after_five)
        self.assertTrue(first["reminder_triggered"])
        self.assertEqual(state[SESSION_ACTIVE_MINUTES], 5)
        self.assertEqual(sum(first["breakdown"].values()), 5)
        self.assertEqual(first["breakdown"], {"work_apps": 2, "message_windows": 1, "browser_tabs": 2})
        self.assertEqual(state[SESSION_OVERTIME_MINUTES], 0)
        self.assertNotIn(SESSION_DEMO_PHASE, state)

        # Repeating the same 17:00-17:05 simulation does not double-count or replay.
        second = apply_activity_to_state(state, HOME, moment=after_five)
        self.assertFalse(second["reminder_triggered"])
        self.assertEqual(state[SESSION_ACTIVE_MINUTES], 5)
        self.assertEqual(state[SESSION_OVERTIME_MINUTES], 0)

        overtime = apply_clock_out_to_state(state, HOME, after_five)
        self.assertEqual(overtime, 5)
        self.assertTrue(state[SESSION_CLOCKED_OUT])
        self.assertEqual(state[SESSION_OVERTIME_MINUTES], 5)

        # Repeating clock-out or simulation after clock-out preserves 5 minutes.
        overtime_again = apply_clock_out_to_state(
            state,
            HOME,
            datetime(2026, 12, 9, 15, 25, tzinfo=timezone.utc),
        )
        self.assertEqual(overtime_again, 5)
        third = apply_activity_to_state(state, HOME, interval_id="extra", moment=after_five)
        self.assertFalse(third["reminder_triggered"])
        self.assertEqual(state[SESSION_ACTIVE_MINUTES], 5)
        self.assertEqual(state[SESSION_OVERTIME_MINUTES], 5)

        # Clocking back in resets the shift cycle cleanly.
        self.assertTrue(apply_clock_in_to_state(state, HOME, after_five))
        self.assertFalse(state[SESSION_CLOCKED_OUT])
        self.assertEqual(state[SESSION_OVERTIME_MINUTES], 0)
        self.assertEqual(state[SESSION_ACTIVE_MINUTES], 0)


class ShiftRoutesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "messages.sqlite3")
        app.config.update(TESTING=True, MESSAGES_DB_PATH=self.db_path)
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def tearDown(self):
        app.config.pop("MESSAGES_DB_PATH", None)
        app.config["TESTING"] = False
        self.temp.cleanup()

    def test_switch_profiles_and_release_held_message_on_clock_in(self):
        self.client.post("/shifts/clock-in?scenario=planning")
        self.client.post("/shifts/simulate?scenario=after_five")
        self.client.post("/shifts/clock-out?scenario=after_five")
        self.client.post("/logout")
        self.client.post("/login", data={"account": "berlin"})
        response = self.client.post(
            "/messages/api/send?scenario=after_five",
            json={"sender": "berlin", "recipient": "cluj", "body": "Review tomorrow", "decision": "standard"},
        )
        self.assertEqual(response.get_json()["action"], "held")
        store = MessageStore(self.db_path)
        self.assertEqual(len(store.list_messages(recipient_key="cluj", status="held")), 1)

        self.client.post("/logout")
        self.client.post("/login", data={"account": "cluj"})
        page = self.client.get("/shifts?scenario=morning")
        self.assertIn(b">Clock in</button>", page.data)
        self.assertNotIn(b">Clock out</button>", page.data)
        self.client.post("/shifts/clock-in?scenario=morning")
        self.assertFalse(store.is_clocked_off("cluj"))
        self.assertEqual(len(store.list_messages(recipient_key="cluj", status="held")), 0)
        self.assertEqual(len(store.list_messages(recipient_key="cluj", status="digest")), 1)

    def test_new_demo_requires_clock_in_before_work_or_clock_out(self):
        page = self.client.get("/shifts?scenario=after_five")
        self.assertIn(b"Not clocked in yet", page.data)
        self.assertIn(b">Clock in</button>", page.data)
        self.assertEqual(self.client.post("/shifts/simulate?scenario=after_five").status_code, 400)
        self.assertEqual(self.client.post("/shifts/clock-out?scenario=after_five").status_code, 400)
        state = self.client.get("/messages/api/state?scenario=after_five").get_json()
        self.assertEqual(state["viewer"]["status_label"], "Scheduled off duty")
        self.client.post("/shifts/clock-in?scenario=after_five")
        state = self.client.get("/messages/api/state?scenario=after_five").get_json()
        self.assertEqual(state["viewer"]["status_label"], "Clocked in")
        # No work before the explicit clock-in should be counted.
        self.assertEqual(self.client.post("/shifts/simulate?scenario=after_five").status_code, 400)
        self.client.post("/shifts/clock-out?scenario=after_five")
        with self.client.session_transaction() as state:
            self.assertEqual(state[SESSION_OVERTIME_MINUTES], 0)

    def test_real_time_hides_simulation_but_keeps_clock_out(self):
        page = self.client.get("/shifts?scenario=real")
        self.assertNotIn(b">Simulate work until selected time</button>", page.data)
        self.assertIn(b">Clock in</button>", page.data)
        self.assertEqual(self.client.post("/shifts/simulate?scenario=real").status_code, 400)

    def test_simulate_reminder_once_and_clock_out_flow(self):
        initial = self.client.get("/shifts")
        self.assertEqual(initial.status_code, 200)
        self.assertIn(b"Not clocked in yet", initial.data)
        self.assertIn(b">Clock in</button>", initial.data)
        self.assertNotIn(b">Simulate work until selected time</button>", initial.data)
        self.assertNotIn(b">Clock out</button>", initial.data)
        self.assertIn(b"Clock in to start the shift", initial.data)
        self.assertIn(b"Work apps", initial.data)
        self.assertIn(b"Message windows", initial.data)
        self.assertIn(b"Browser tabs", initial.data)
        # Verify integration with Mede's updated base.html walkthrough nav.
        self.assertIn(b"Next: Messages", initial.data)

        # The user clocks in before simulating after-hours work.
        self.client.post("/shifts/clock-in?scenario=planning")
        # POST then redirect shows the private reminder once.
        sim_resp = self.client.post("/shifts/simulate?scenario=after_five")
        self.assertEqual(sim_resp.status_code, 302)
        after_sim = self.client.get(sim_resp.headers["Location"])
        self.assertEqual(after_sim.status_code, 200)
        self.assertIn(b"Private in-app reminder", after_sim.data)
        self.assertNotIn(b">Simulate work until selected time</button>", after_sim.data)
        self.assertIn(b"<strong>5 min</strong>", after_sim.data)
        self.assertIn(b"Overtime so far", after_sim.data)
        self.assertIn(b"Will be recorded when you clock out", after_sim.data)

        # Refreshing / revisiting does not replay the reminder.
        refreshed = self.client.get("/shifts")
        self.assertEqual(refreshed.status_code, 200)
        self.assertNotIn(b"Private in-app reminder", refreshed.data)
        self.assertIn(b"Wrap-up reminder already delivered", refreshed.data)

        # Clock out records 5 overtime minutes in the session and syncs MessageStore.
        clock_resp = self.client.post("/shifts/clock-out", follow_redirects=True)
        self.assertEqual(clock_resp.status_code, 200)
        self.assertIn(b"Clocked out at 17:05", clock_resp.data)
        self.assertIn(b">Clock in</button>", clock_resp.data)
        self.assertNotIn(b">Simulate work until selected time</button>", clock_resp.data)
        self.assertNotIn(b">Clock out</button>", clock_resp.data)
        self.assertIn(b"Recorded at clock-out", clock_resp.data)
        store = MessageStore(self.db_path)
        self.assertTrue(store.is_clocked_off("cluj"))

        with self.client.session_transaction() as sess:
            self.assertEqual(sess[SESSION_DEMO_PHASE], "after_five")
            self.assertEqual(sess[SESSION_ACTIVE_MINUTES], 5)
            self.assertEqual(sess[SESSION_OVERTIME_MINUTES], 5)
            self.assertTrue(sess[SESSION_CLOCKED_OUT])

        # Repeating simulation and clock-out keeps overtime at 5 without replaying reminder.
        repeat_sim = self.client.post("/shifts/simulate", follow_redirects=True)
        self.assertNotIn(b"Private in-app reminder", repeat_sim.data)
        repeat_clock = self.client.post("/shifts/clock-out", follow_redirects=True)
        self.assertIn(b"Overtime stays at 5 min", repeat_clock.data)

        with self.client.session_transaction() as sess:
            self.assertEqual(sess[SESSION_ACTIVE_MINUTES], 5)
            self.assertEqual(sess[SESSION_OVERTIME_MINUTES], 5)

        # A message sent while clocked off is held, then released on clock-in.
        luca_client = app.test_client()
        luca_client.post("/login", data={"account": "berlin"})
        luca_client.post(
            "/messages/api/send?scenario=overlap",
            json={"sender": "berlin", "recipient": "cluj", "body": "Hold until clock-in", "decision": "standard"},
        )
        self.assertEqual(len(store.list_messages(recipient_key="cluj", status="held")), 1)

        # Clocking back in resets clock-out state, overtime, and syncs MessageStore.
        clock_in_resp = self.client.post("/shifts/clock-in", follow_redirects=True)
        self.assertEqual(clock_in_resp.status_code, 200)
        self.assertIn(b"Clocked in since", clock_in_resp.data)
        self.assertNotIn(b">Clock in</button>", clock_in_resp.data)
        self.assertNotIn(b">Simulate work until selected time</button>", clock_in_resp.data)
        self.assertIn(b">Clock out</button>", clock_in_resp.data)
        self.assertIn(b"Will be recorded when you clock out", clock_in_resp.data)
        self.assertFalse(store.is_clocked_off("cluj"))
        self.assertEqual(len(store.list_messages(recipient_key="cluj", status="held")), 0)
        self.assertEqual(len(store.list_messages(recipient_key="cluj", status="digest")), 1)


if __name__ == "__main__":
    unittest.main()
