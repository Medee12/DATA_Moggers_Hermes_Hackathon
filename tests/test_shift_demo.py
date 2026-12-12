import unittest
from datetime import datetime, timezone

from app import app
from core.demo import HOME
from features.shifts.domain import (
    DEFAULT_INTERVAL_ID,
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

        # Already clocked in initially; calling clock-in is an idempotent no-op.
        self.assertFalse(apply_clock_in_to_state(state, HOME, after_five))

        first = apply_activity_to_state(state, HOME, moment=after_five)
        self.assertTrue(first["reminder_triggered"])
        self.assertEqual(state[SESSION_ACTIVE_MINUTES], 5)
        self.assertEqual(sum(first["breakdown"].values()), 5)
        self.assertEqual(first["breakdown"], {"work_apps": 2, "message_windows": 1, "browser_tabs": 2})
        self.assertEqual(state[SESSION_OVERTIME_MINUTES], 0)
        self.assertEqual(state[SESSION_DEMO_PHASE], "after_five")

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
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def test_simulate_reminder_once_and_clock_out_flow(self):
        initial = self.client.get("/shifts")
        self.assertEqual(initial.status_code, 200)
        self.assertIn(b"Clocked in", initial.data)
        self.assertIn(b"0 min until you clock out", initial.data)
        self.assertIn(b"Work apps", initial.data)
        self.assertIn(b"Message windows", initial.data)
        self.assertIn(b"Browser tabs", initial.data)
        # Verify integration with Mede's updated base.html walkthrough nav.
        self.assertIn(b"Next: Messages", initial.data)

        # POST then redirect shows the private reminder once.
        sim_resp = self.client.post("/shifts/simulate")
        self.assertEqual(sim_resp.status_code, 302)
        after_sim = self.client.get(sim_resp.headers["Location"])
        self.assertEqual(after_sim.status_code, 200)
        self.assertIn(b"Private in-app reminder", after_sim.data)
        self.assertIn(b"<strong>5 min</strong>", after_sim.data)

        # Refreshing / revisiting does not replay the reminder.
        refreshed = self.client.get("/shifts")
        self.assertEqual(refreshed.status_code, 200)
        self.assertNotIn(b"Private in-app reminder", refreshed.data)
        self.assertIn(b"Wrap-up reminder already delivered", refreshed.data)

        # Clock out records 5 overtime minutes in the session.
        clock_resp = self.client.post("/shifts/clock-out", follow_redirects=True)
        self.assertEqual(clock_resp.status_code, 200)
        self.assertIn(b"Clocked out at 17:05", clock_resp.data)
        self.assertIn(b"Recorded at clock-out", clock_resp.data)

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

        # Clocking back in resets clock-out state and overtime back to 0.
        clock_in_resp = self.client.post("/shifts/clock-in", follow_redirects=True)
        self.assertEqual(clock_in_resp.status_code, 200)
        self.assertIn(b"Clocked in since", clock_in_resp.data)
        self.assertIn(b"0 min until you clock out", clock_in_resp.data)

    def test_api_activity_endpoint(self):
        first = self.client.post(
            "/api/activity",
            json={
                "minutes": 5,
                "source": "teams_web",
                "tab": "Microsoft Teams",
                "category": "message_windows",
                "interval_id": DEFAULT_INTERVAL_ID,
            },
        )
        self.assertEqual(first.status_code, 200)
        data = first.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["active_minutes"], 5)
        self.assertEqual(data["breakdown"]["message_windows"], 5)
        self.assertEqual(data["recorded_overtime_minutes"], 0)
        self.assertTrue(data["reminder_triggered"])
        self.assertEqual(data["demo_phase"], "after_five")

        repeat = self.client.post("/api/activity", json={"minutes": 5})
        self.assertEqual(repeat.status_code, 200)
        repeat_data = repeat.get_json()
        self.assertEqual(repeat_data["active_minutes"], 5)
        self.assertFalse(repeat_data["reminder_triggered"])

        bad = self.client.post("/api/activity", json={"minutes": -3})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
