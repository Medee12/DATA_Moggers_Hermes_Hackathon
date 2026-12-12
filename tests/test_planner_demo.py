"""Unit tests for Person 3 (Planner): scheduling rules and interactive screen."""

import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app import app
from core.demo import TEAMS, Team
from features.planner.domain import (
    DEMO_GUIDED_START,
    ana_focus_block,
    find_earliest_slot,
    plan_meeting,
    resolve_search_start,
)


class PlannerDomainTests(unittest.TestCase):
    def test_first_slot_without_focus_matches_three_city_plan(self):
        result = plan_meeting(DEMO_GUIDED_START, focus_enabled=False)

        self.assertTrue(result.has_slot)
        self.assertEqual(
            result.slot,
            (
                datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc),
                datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc),
            ),
        )
        ranges = {item.team_key: item.time_range for item in result.local_slots}
        self.assertEqual(
            ranges,
            {
                "cluj": "16:00–16:30",
                "berlin": "15:00–15:30",
                "new_york": "09:00–09:30",
            },
        )
        self.assertTrue(all(item.finishes_by_shift_end for item in result.local_slots))
        self.assertTrue(all(item.local_date == "Wed, 09 Dec 2026" for item in result.local_slots))

    def test_focus_block_moves_meeting_by_thirty_minutes_in_all_cities(self):
        result = plan_meeting(DEMO_GUIDED_START, focus_enabled=True)

        self.assertTrue(result.has_slot)
        self.assertEqual(
            result.slot,
            (
                datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc),
                datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
            ),
        )
        ranges = {item.team_key: item.time_range for item in result.local_slots}
        self.assertEqual(
            ranges,
            {
                "cluj": "16:30–17:00",
                "berlin": "15:30–16:00",
                "new_york": "09:30–10:00",
            },
        )
        self.assertTrue(all(item.finishes_by_shift_end for item in result.local_slots))

    def test_empty_result_when_remaining_window_is_too_short(self):
        # 16:55 Cluj = 14:55 UTC, only 5 minutes left before Ana's 17:00 shift end.
        closing = datetime(2026, 12, 9, 14, 55, tzinfo=timezone.utc)
        self.assertIsNone(find_earliest_slot(closing, focus_enabled=False))

        # 17:05 Cluj = 15:05 UTC, after Ana's shift end.
        after_five = datetime(2026, 12, 9, 15, 5, tzinfo=timezone.utc)
        self.assertIsNone(find_earliest_slot(after_five, focus_enabled=False))

    def test_empty_result_when_focus_and_extra_block_cover_entire_overlap(self):
        extra = (
            (
                datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc),
                datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
            ),
        )
        result = plan_meeting(DEMO_GUIDED_START, focus_enabled=True, extra_blocked=extra)
        self.assertFalse(result.has_slot)
        self.assertEqual(result.local_slots, ())
        # Shared shift overlap is still available for context in the empty state.
        self.assertIsNotNone(result.shared_overlap)

    def test_empty_result_when_teams_do_not_overlap(self):
        non_overlapping = (
            Team("cluj", "Cluj-Napoca", "Europe/Bucharest", 9, 11),
            Team("new_york", "New York", "America/New_York", 9, 17),
        )
        self.assertIsNone(find_earliest_slot(DEMO_GUIDED_START, teams=non_overlapping))

    def test_rejects_naive_datetime(self):
        with self.assertRaises(ValueError):
            find_earliest_slot(datetime(2026, 12, 9, 13, 55))

    def test_ana_focus_block_is_timezone_aware_cluj_interval(self):
        start, end = ana_focus_block(DEMO_GUIDED_START)
        self.assertEqual(start, datetime(2026, 12, 9, 16, 0, tzinfo=ZoneInfo("Europe/Bucharest")))
        self.assertEqual(end, datetime(2026, 12, 9, 16, 30, tzinfo=ZoneInfo("Europe/Bucharest")))

    def test_resolve_search_start_respects_demo_phases(self):
        overlap_snapshot = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
        closing_snapshot = datetime(2026, 12, 9, 14, 55, tzinfo=timezone.utc)
        morning_snapshot = datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)

        self.assertEqual(resolve_search_start("planning", DEMO_GUIDED_START), DEMO_GUIDED_START)
        self.assertEqual(resolve_search_start("overlap", overlap_snapshot), DEMO_GUIDED_START)
        self.assertEqual(resolve_search_start("closing", closing_snapshot), closing_snapshot)
        self.assertEqual(resolve_search_start("morning", morning_snapshot), morning_snapshot)

    def test_next_workday_morning_plans_thursday_slot(self):
        thursday_morning = datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)
        result = plan_meeting(thursday_morning, teams=TEAMS, focus_enabled=False)
        self.assertTrue(result.has_slot)
        self.assertEqual(result.slot_for("cluj").time_range, "16:00–16:30")
        self.assertEqual(result.slot_for("cluj").local_date, "Thu, 10 Dec 2026")


class PlannerPageTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def test_planner_renders_sun_and_three_initial_local_ranges(self):
        response = self.client.get("/planner")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("sun.svg", html)
        self.assertIn("Ana · Cluj-Napoca", html)
        self.assertIn("Luca · Berlin", html)
        self.assertIn("Sam · New York", html)
        self.assertIn("16:00–16:30 EET", html)
        self.assertIn("15:00–15:30 CET", html)
        self.assertIn("09:00–09:30 EST", html)
        self.assertIn("Wed, 09 Dec 2026", html)
        self.assertIn("Add Ana’s focus block", html)

    def test_toggle_focus_block_persists_in_session_and_recomputes(self):
        post_on = self.client.post(
            "/planner/focus?scenario=overlap",
            data={"focus_enabled": "1", "scenario": "overlap"},
        )
        self.assertEqual(post_on.status_code, 302)
        self.assertIn("/planner?scenario=overlap", post_on.headers["Location"])

        with self.client.session_transaction() as sess:
            self.assertIs(sess.get("focus_enabled"), True)

        after_on = self.client.get(post_on.headers["Location"]).get_data(as_text=True)
        self.assertIn("16:30–17:00 EET", after_on)
        self.assertIn("15:30–16:00 CET", after_on)
        self.assertIn("09:30–10:00 EST", after_on)
        self.assertIn("Remove Ana’s focus block", after_on)
        self.assertIn("Moved around Ana’s focus block", after_on)

        # Refresh keeps the focus block enabled and does not reset the slot.
        refreshed = self.client.get("/planner").get_data(as_text=True)
        self.assertIn("16:30–17:00 EET", refreshed)

        # Removing the focus block moves the slot back to 16:00 Cluj.
        post_off = self.client.post(
            "/planner/focus?scenario=overlap",
            data={"focus_enabled": "0", "scenario": "overlap"},
            follow_redirects=True,
        )
        self.assertEqual(post_off.status_code, 200)
        with self.client.session_transaction() as sess:
            self.assertIs(sess.get("focus_enabled"), False)

        after_off = post_off.get_data(as_text=True)
        self.assertIn("16:00–16:30 EET", after_off)
        self.assertIn("15:00–15:30 CET", after_off)
        self.assertIn("09:00–09:30 EST", after_off)

    def test_planner_renders_readable_empty_state_when_no_slot_fits(self):
        for scenario in ("closing", "overtime"):
            with self.subTest(scenario=scenario):
                response = self.client.get(f"/planner?scenario={scenario}")
                self.assertEqual(response.status_code, 200)
                html = response.get_data(as_text=True)
                self.assertIn("No slot available", html)
                self.assertIn("No 30-minute slot fits in the remaining shared working window.", html)
                self.assertIn("16:00–17:00 EET", html)

    def test_planner_respects_demo_phase_in_session(self):
        with self.client.session_transaction() as sess:
            sess["demo_phase"] = "overtime"
        html = self.client.get("/planner").get_data(as_text=True)
        self.assertIn("No slot available", html)

        with self.client.session_transaction() as sess:
            sess["demo_phase"] = "planning"
        html_planning = self.client.get("/planner").get_data(as_text=True)
        self.assertIn("16:00–16:30 EET", html_planning)

    def test_planner_adapts_primary_card_to_signed_in_teammate(self):
        self.client.post("/login", data={"account": "new_york"})
        html = self.client.get("/planner").get_data(as_text=True)
        self.assertIn("First 30-minute slot · New York", html)
        self.assertIn("09:00–09:30 EST", html)
        self.assertIn("16:00–16:30 EET", html)


if __name__ == "__main__":
    unittest.main()
