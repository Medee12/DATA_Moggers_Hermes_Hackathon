"""Unit tests for Person 3 (Planner): scheduling rules, mock SQLite calendar DB, and UI."""

import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app import app
from core.demo import TEAMS, Team
from features.planner.calendar_db import (
    SAMPLE_DIR,
    add_event_to_calendar,
    get_calendar,
    import_calendar_file,
    import_sample_calendar,
    init_db,
    list_calendars,
    parse_ics_calendar,
    parse_json_calendar,
    reset_db,
    schedule_meeting,
)
from features.planner.domain import (
    DEMO_GUIDED_START,
    ana_focus_block,
    find_available_slots,
    find_earliest_slot,
    plan_meeting,
    plan_meeting_from_calendars,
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
                "cluj_radu": "16:00–16:30",
                "dublin": "14:00–14:30",
                "amsterdam": "15:00–15:30",
                "sao_paulo": "11:00–11:30",
                "toronto": "09:00–09:30",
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
                "cluj_radu": "16:30–17:00",
                "dublin": "14:30–15:00",
                "amsterdam": "15:30–16:00",
                "sao_paulo": "11:30–12:00",
                "toronto": "09:30–10:00",
            },
        )
        self.assertTrue(all(item.finishes_by_shift_end for item in result.local_slots))

    def test_empty_result_when_remaining_window_is_too_short(self):
        closing = datetime(2026, 12, 9, 14, 55, tzinfo=timezone.utc)
        self.assertIsNone(find_earliest_slot(closing, focus_enabled=False))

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


class MockCalendarDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_planner.db"
        init_db(self.db_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_seeds_three_default_calendars_and_finds_two_open_slots(self):
        calendars = list_calendars(self.db_path)
        self.assertEqual(
            [cal.person_key for cal in calendars],
            ["cluj", "berlin", "new_york", "cluj_radu", "dublin", "amsterdam", "sao_paulo", "toronto"],
        )

        slots = find_available_slots(
            DEMO_GUIDED_START,
            calendars=calendars,
            duration_minutes=30,
            focus_enabled=False,
        )
        self.assertEqual(
            slots,
            (
                (
                    datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc),
                    datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc),
                ),
                (
                    datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc),
                    datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
                ),
            ),
        )

    def test_parse_ics_handles_tzid_utc_folded_lines_and_all_day_holiday(self):
        ics_text = (
            "BEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "X-WR-CALNAME:Maya (London)\r\n"
            "X-WR-TIMEZONE:Europe/London\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART:20261209T140000Z\r\n"
            "DTEND:20261209T143000Z\r\n"
            "SUMMARY:Design\r\n"
            "  Review\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART;VALUE=DATE:20261210\r\n"
            "DTEND;VALUE=DATE:20261211\r\n"
            "SUMMARY:National Holiday\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        payload = parse_ics_calendar(ics_text, default_timezone="Europe/London")
        self.assertEqual(payload.name, "Maya")
        self.assertEqual(payload.city, "London")
        self.assertEqual(payload.timezone, "Europe/London")
        self.assertEqual(len(payload.events), 2)
        self.assertEqual(payload.events[0].title, "Design Review")
        self.assertEqual(payload.events[1].kind, "holiday")

    def test_parse_json_supports_object_and_event_list(self):
        obj_payload = parse_json_calendar(
            json.dumps(
                {
                    "name": "Elena",
                    "city": "Madrid",
                    "timezone": "Europe/Madrid",
                    "events": [
                        {
                            "title": "QA Triage",
                            "start": "2026-12-09T15:15:00",
                            "end": "2026-12-09T15:45:00",
                        }
                    ],
                }
            )
        )
        self.assertEqual(obj_payload.name, "Elena")
        self.assertEqual(len(obj_payload.events), 1)
        self.assertEqual(
            obj_payload.events[0].start_utc,
            datetime(2026, 12, 9, 14, 15, tzinfo=timezone.utc),
        )

        list_payload = parse_json_calendar(
            json.dumps([{"title": "Public Holiday", "date": "2026-12-09"}]),
            default_timezone="Europe/Paris",
        )
        self.assertEqual(len(list_payload.events), 1)
        self.assertEqual(list_payload.events[0].kind, "holiday")

    def test_sample_calendars_shift_split_and_block_slots(self):
        # 1. Maya (.ics) blocks 14:00-14:30 UTC -> shifts meeting to 16:30-17:00 Cluj.
        maya, count = import_sample_calendar("maya_london", db_path=self.db_path)
        self.assertEqual(count, 3)
        calendars = list_calendars(self.db_path)
        result_with_maya = plan_meeting_from_calendars(
            DEMO_GUIDED_START,
            calendars=calendars,
            duration_minutes=30,
            focus_enabled=False,
        )
        self.assertTrue(result_with_maya.has_slot)
        self.assertEqual(result_with_maya.slot_for("cluj").time_range, "16:30–17:00")
        self.assertEqual(result_with_maya.slot_for(maya.person_key).time_range, "14:30–15:00")

        # 2. Elena (.json) blocks 14:15-14:45 UTC -> 30-min empty, 15-min finds two slots.
        reset_db(self.db_path)
        import_sample_calendar("elena_madrid", db_path=self.db_path)
        calendars_elena = list_calendars(self.db_path)
        no_30 = plan_meeting_from_calendars(
            DEMO_GUIDED_START, calendars=calendars_elena, duration_minutes=30
        )
        self.assertFalse(no_30.has_slot)

        two_15 = plan_meeting_from_calendars(
            DEMO_GUIDED_START, calendars=calendars_elena, duration_minutes=15
        )
        self.assertEqual(len(two_15.available_slots), 2)
        self.assertEqual(
            [opt.slot_for("cluj").time_range for opt in two_15.available_slots],
            ["16:00–16:15", "16:45–17:00"],
        )

        # 3. Pierre (.ics) national holiday blocks the whole day.
        reset_db(self.db_path)
        import_sample_calendar("pierre_paris_holiday", db_path=self.db_path)
        calendars_pierre = list_calendars(self.db_path)
        blocked = plan_meeting_from_calendars(
            DEMO_GUIDED_START, calendars=calendars_pierre, duration_minutes=30
        )
        self.assertFalse(blocked.has_slot)
        self.assertTrue(any(s.has_holiday for s in blocked.day_summaries))

    def test_full_day_search_for_europe_pair_skips_morning_meetings(self):
        calendars = [cal for cal in list_calendars(self.db_path) if cal.person_key in {"cluj", "berlin"}]
        result = plan_meeting_from_calendars(
            DEMO_GUIDED_START,
            calendars=calendars,
            duration_minutes=30,
            search_full_day=True,
        )
        self.assertTrue(result.has_slot)
        # Cluj 09:00-17:00 & Berlin 09:00-17:00 overlap 10:00-17:00 Cluj.
        # Luca has 09:30-10:00 CET = 10:30-11:00 Cluj, so earliest slot is 10:00-10:30 Cluj.
        self.assertEqual(result.slot_for("cluj").time_range, "10:00–10:30")
        self.assertEqual(result.slot_for("berlin").time_range, "09:00–09:30")
        # 10:30-11:00 Cluj must NOT appear because Luca has Daily standup.
        cluj_ranges = [opt.slot_for("cluj").time_range for opt in result.available_slots]
        self.assertNotIn("10:30–11:00", cluj_ranges)

    def test_schedule_meeting_adds_to_all_calendars_and_prevents_double_booking(self):
        start_utc = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
        end_utc = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)

        group_id, booked = schedule_meeting(
            ["cluj", "berlin", "new_york"],
            title="Release handoff",
            description="Review staging checklist and rollback plan.",
            start_utc=start_utc,
            end_utc=end_utc,
            created_by="cluj",
            db_path=self.db_path,
        )
        self.assertTrue(group_id)
        self.assertEqual([p.person_key for p in booked], ["cluj", "berlin", "new_york"])

        for key in ("cluj", "berlin", "new_york"):
            cal = get_calendar(key, self.db_path)
            matching = [ev for ev in cal.events if ev.title == "Release handoff"]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0].description, "Review staging checklist and rollback plan.")
            self.assertEqual(matching[0].created_by, "cluj")
            self.assertEqual(matching[0].meeting_group_id, group_id)

        # Attempting to schedule a second meeting in the same slot raises ValueError.
        with self.assertRaises(ValueError):
            schedule_meeting(
                ["cluj", "berlin", "new_york"],
                title="Conflicting sync",
                start_utc=start_utc,
                end_utc=end_utc,
                created_by="cluj",
                db_path=self.db_path,
            )

        # Direct add_event_to_calendar for a meeting also blocks double-booking.
        with self.assertRaises(ValueError):
            add_event_to_calendar(
                "new_york",
                title="Double booked",
                start_local="2026-12-09T09:30:00",
                end_local="2026-12-09T10:00:00",
                kind="meeting",
                db_path=self.db_path,
            )

    def test_init_db_migrates_legacy_calendar_events_table(self):
        legacy_path = Path(self.tmp_dir.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_path))
        conn.executescript(
            """
            CREATE TABLE calendars (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_key TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                city TEXT NOT NULL,
                timezone TEXT NOT NULL,
                shift_start_hour INTEGER NOT NULL DEFAULT 9,
                shift_end_hour INTEGER NOT NULL DEFAULT 17,
                is_default INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'seed',
                created_at TEXT NOT NULL
            );
            CREATE TABLE calendar_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                calendar_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                start_utc TEXT NOT NULL,
                end_utc TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'meeting',
                enabled INTEGER NOT NULL DEFAULT 1
            );
            """
        )
        conn.commit()
        conn.close()

        init_db(legacy_path)
        calendars = list_calendars(legacy_path)
        self.assertEqual(len(calendars), 8)
        self.assertEqual(
            calendars[0].events[0].description,
            "Verify payments-api 3x peak capacity while US is off for Thanksgiving.",
        )


class PlannerPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "page_planner.db"
        self.prev_db_path = app.config.get("PLANNER_DB_PATH")
        app.config["PLANNER_DB_PATH"] = str(self.db_path)
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def tearDown(self):
        if self.prev_db_path is None:
            app.config.pop("PLANNER_DB_PATH", None)
        else:
            app.config["PLANNER_DB_PATH"] = self.prev_db_path
        self.tmp_dir.cleanup()

    def test_planner_renders_sun_and_three_initial_local_ranges(self):
        response = self.client.get("/planner")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("gh-logo-svg", html)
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

        refreshed = self.client.get("/planner").get_data(as_text=True)
        self.assertIn("16:30–17:00 EET", refreshed)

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

    def test_upload_multiple_calendar_files_recomputes_slots_and_reset_restores(self):
        maya_bytes = (SAMPLE_DIR / "maya_london.ics").read_bytes()
        elena_bytes = (SAMPLE_DIR / "elena_madrid.json").read_bytes()

        upload_resp = self.client.post(
            "/planner/calendars/upload",
            data={
                "calendar_files": [
                    (io.BytesIO(maya_bytes), "maya_london.ics"),
                    (io.BytesIO(elena_bytes), "elena_madrid.json"),
                ]
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(upload_resp.status_code, 200)
        html = upload_resp.get_data(as_text=True)
        self.assertIn("Maya · London", html)
        self.assertIn("Elena · Madrid", html)
        # Together, Maya (14:00-14:30) and Elena (14:15-14:45) leave only 14:45-15:00 UTC (15 min).
        self.assertIn("No slot available", html)

        # Switch duration to 15 min -> immediately finds 16:45-17:00 Cluj / 14:45-15:00 London!
        filter_resp = self.client.post(
            "/planner/filter",
            data={
                "calendars": ["cluj", "berlin", "new_york", "maya_london", "madrid"],
                "duration": "15",
                "search_scope": "after_clock",
            },
            follow_redirects=True,
        )
        self.assertEqual(filter_resp.status_code, 200)
        html_15 = filter_resp.get_data(as_text=True)
        self.assertIn("16:45–17:00 EET", html_15)
        self.assertIn("14:45–15:00 GMT", html_15)

        # Reset mock DB restores default 8 calendars and 16:00-16:30 EET slot.
        reset_resp = self.client.post("/planner/calendars/reset", follow_redirects=True)
        self.assertEqual(reset_resp.status_code, 200)
        html_reset = reset_resp.get_data(as_text=True)
        self.assertIn("16:00–16:30 EET", html_reset)
        self.assertEqual(len(list_calendars(self.db_path)), 8)

    def test_load_sample_calendar_and_add_and_remove_event_routes(self):
        sample_resp = self.client.post(
            "/planner/calendars/sample",
            data={"sample_id": "maya_london"},
            follow_redirects=True,
        )
        self.assertEqual(sample_resp.status_code, 200)
        html = sample_resp.get_data(as_text=True)
        # Maya blocks 16:00-16:30 Cluj -> moves slot to 16:30-17:00 Cluj!
        self.assertIn("16:30–17:00 EET", html)
        self.assertIn("14:30–15:00 GMT", html)

        # Adding a busy meeting on Luca's calendar at 15:30-16:00 Berlin blocks the remaining slot.
        add_resp = self.client.post(
            "/planner/events/add",
            data={
                "person_key": "berlin",
                "title": "Emergency sync",
                "kind": "meeting",
                "event_date": "2026-12-09",
                "start_time": "15:30",
                "end_time": "16:00",
            },
            follow_redirects=True,
        )
        self.assertEqual(add_resp.status_code, 200)
        self.assertIn("No slot available", add_resp.get_data(as_text=True))

        # Removing Maya's uploaded calendar works via delete endpoint.
        del_resp = self.client.post(
            "/planner/calendars/maya_london/delete",
            follow_redirects=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertIn("16:00–16:30 EET", del_resp.get_data(as_text=True))

    def test_participant_search_selectable_option2_booking_and_no_double_booking(self):
        page_html = self.client.get("/planner").get_data(as_text=True)
        # Search bar, selectable radio options for Earliest & Option 2, title + description inputs.
        self.assertIn('id="participant-search"', page_html)
        self.assertIn('name="selected_slot"', page_html)
        self.assertIn("Option 2", page_html)
        self.assertIn('id="meeting-title"', page_html)
        self.assertIn('id="meeting-description"', page_html)

        # Book Option 2 (14:30-15:00 UTC = 16:30-17:00 Cluj / 15:30-16:00 Berlin / 09:30-10:00 NY).
        option2_val = "2026-12-09T14:30:00+00:00|2026-12-09T15:00:00+00:00"
        book_resp = self.client.post(
            "/planner/meetings/create",
            data={
                "selected_slot": option2_val,
                "calendars": ["cluj", "berlin", "new_york"],
                "title": "Q4 Launch Sync",
                "description": "Finalize rollout steps and owner handoffs.",
            },
            follow_redirects=True,
        )
        self.assertEqual(book_resp.status_code, 200)
        html_after = book_resp.get_data(as_text=True)
        self.assertIn("Scheduled &#39;Q4 Launch Sync&#39; for Ana, Luca, Sam", html_after)
        self.assertIn("Finalize rollout steps and owner handoffs.", html_after)
        # Only 1 open slot remains (Earliest 16:00-16:30 EET), Option 2 is no longer open!
        self.assertIn("Choose an open 30-minute slot (1)", html_after)
        self.assertNotIn("<strong>Option 2</strong>", html_after)
        self.assertNotIn(option2_val, html_after)

        # Attempting to book the same Option 2 slot a second time is rejected.
        dup_resp = self.client.post(
            "/planner/meetings/create",
            data={
                "selected_slot": option2_val,
                "calendars": ["cluj", "berlin", "new_york"],
                "title": "Duplicate Meeting",
                "description": "Should be blocked",
            },
            follow_redirects=True,
        )
        self.assertEqual(dup_resp.status_code, 200)
        dup_html = dup_resp.get_data(as_text=True)
        self.assertIn("Cannot schedule two meetings in the same time slot", dup_html)
        self.assertNotIn("Duplicate Meeting", dup_html)

    def test_cannot_cancel_another_persons_event_from_anas_account(self):
        # Signed in as Ana (cluj). Fetch Sam's and Ana's event IDs.
        sam_cal = get_calendar("new_york", self.db_path)
        ana_cal = get_calendar("cluj", self.db_path)
        sam_event = next(
            ev for ev in sam_cal.events if ev.start_utc.date().isoformat() == "2026-12-09"
        )
        ana_meeting = next(
            ev
            for ev in ana_cal.events
            if ev.kind == "meeting" and ev.start_utc.date().isoformat() == "2026-12-09"
        )

        # UI should NOT render a delete form for Sam's event, but SHOULD for Ana's own meeting.
        html = self.client.get("/planner").get_data(as_text=True)
        self.assertNotIn(f"/planner/events/{sam_event.id}/delete", html)
        self.assertIn(f"/planner/events/{ana_meeting.id}/delete", html)

        # Direct POST attempting to cancel Sam's event from Ana's account is blocked.
        resp = self.client.post(
            f"/planner/events/{sam_event.id}/delete",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("You cannot cancel Sam’s event from Ana’s account.", resp.get_data(as_text=True))
        sam_cal_after = get_calendar("new_york", self.db_path)
        self.assertIn(sam_event.id, [ev.id for ev in sam_cal_after.events])

        # Ana CAN cancel her own booked meeting (cancelling it for all attendees as organizer).
        option2_val = "2026-12-09T14:30:00+00:00|2026-12-09T15:00:00+00:00"
        self.client.post(
            "/planner/meetings/create",
            data={
                "selected_slot": option2_val,
                "calendars": ["cluj", "berlin", "new_york"],
                "title": "Team Retro",
                "description": "Share wins and blockers",
            },
        )
        ana_booked = next(
            ev for ev in get_calendar("cluj", self.db_path).events if ev.title == "Team Retro"
        )
        cancel_resp = self.client.post(
            f"/planner/events/{ana_booked.id}/delete",
            follow_redirects=True,
        )
        self.assertEqual(cancel_resp.status_code, 200)
        self.assertIn("Cancelled &#39;Team Retro&#39; for all participants", cancel_resp.get_data(as_text=True))
        for key in ("cluj", "berlin", "new_york"):
            self.assertFalse(
                any(ev.title == "Team Retro" for ev in get_calendar(key, self.db_path).events)
            )

        # Sign in as Sam -> Sam CAN cancel Sam's own event, CANNOT cancel Ana's.
        self.client.post("/login", data={"account": "new_york"})
        sam_html = self.client.get("/planner").get_data(as_text=True)
        self.assertIn(f"/planner/events/{sam_event.id}/delete", sam_html)
        self.assertNotIn(f"/planner/events/{ana_meeting.id}/delete", sam_html)

        blocked_sam = self.client.post(
            f"/planner/events/{ana_meeting.id}/delete",
            follow_redirects=True,
        )
        self.assertIn("You cannot cancel Ana’s event from Sam’s account.", blocked_sam.get_data(as_text=True))
        self.assertIn(ana_meeting.id, [ev.id for ev in get_calendar("cluj", self.db_path).events])


if __name__ == "__main__":
    unittest.main()
