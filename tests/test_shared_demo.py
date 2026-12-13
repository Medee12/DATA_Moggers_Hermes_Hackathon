import os
import tempfile
import unittest

from app import app
from features.messages.store import MessageStore
from features.planner.calendar_db import import_sample_calendar, list_calendars


class SharedDemoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp.name, "messages.sqlite3")
        self.planner_path = os.path.join(self.temp.name, "planner.sqlite3")
        app.config.update(TESTING=True, MESSAGES_DB_PATH=self.db_path, PLANNER_DB_PATH=self.planner_path)
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def tearDown(self):
        app.config.pop("MESSAGES_DB_PATH", None)
        app.config.pop("PLANNER_DB_PATH", None)
        app.config["TESTING"] = False
        self.temp.cleanup()

    def test_overview_selection_is_visible_in_my_shift(self):
        for scenario, clock, label in (
            ("planning", "15:55", "Within scheduled hours"),
            ("closing", "16:55", "Within scheduled hours"),
            ("after_five", "17:05", "After scheduled end"),
            ("overtime", "17:20", "After scheduled end"),
            ("morning", "09:00", "Within scheduled hours"),
        ):
            with self.subTest(scenario=scenario):
                self.client.get("/?scenario=" + scenario)
                shift = self.client.get("/shifts?scenario=" + scenario).get_data(as_text=True)
                self.assertIn("Selected demo time", shift)
                self.assertIn("<strong>" + clock + "</strong>", shift)
                self.assertIn(label, shift)

    def test_shift_relative_scenarios_for_each_profile(self):
        for account, city in (("cluj", "Cluj-Napoca"), ("berlin", "Berlin"), ("new_york", "New York")):
            self.client.post("/logout")
            self.client.post("/login", data={"account": account})
            for scenario, clock in (
                ("planning", "15:55"),
                ("closing", "16:55"),
                ("after_five", "17:05"),
                ("overtime", "17:20"),
                ("morning", "09:00"),
            ):
                with self.subTest(account=account, scenario=scenario):
                    overview = self.client.get("/?scenario=" + scenario).get_data(as_text=True)
                    self.assertIn(clock, overview)
                    shift = self.client.get("/shifts?scenario=" + scenario).get_data(as_text=True)
                    self.assertIn("<strong>" + clock + "</strong>", shift)
                    state = self.client.get("/messages/api/state?scenario=" + scenario).get_json()
                    person = next(p for p in state["team_statuses"] if p["key"] == account)
                    self.assertTrue(person["clock"].startswith(clock), (city, scenario, person["clock"]))

    def test_work_simulation_uses_lucas_local_shift(self):
        self.client.post("/logout")
        self.client.post("/login", data={"account": "berlin"})
        self.client.post("/shifts/clock-in?scenario=planning")
        self.client.get("/?scenario=overtime")
        page = self.client.get("/shifts?scenario=overtime").get_data(as_text=True)
        self.assertIn("<strong>17:20</strong>", page)
        self.assertIn(">Simulate work until selected time</button>", page)
        page = self.client.post("/shifts/simulate?scenario=overtime", follow_redirects=True).get_data(as_text=True)
        self.assertIn("<strong>17:20</strong>", page)
        self.assertIn("<strong>20 min</strong>", page)
        self.assertIn("Overtime so far", page)
        self.assertIn("Will be recorded when you clock out", page)
        self.assertNotIn("0 min until you clock out", page)
        self.assertIn("Private in-app reminder", page)
        self.assertIn("17:20", self.client.get("/").get_data(as_text=True))
        page = self.client.post("/shifts/clock-out?scenario=overtime", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Overtime stays at 20 min", page)

    def test_demo_moment_and_message_flow_follow_profile_switches(self):
        self.client.post("/shifts/clock-in?scenario=planning")
        self.client.get("/?scenario=after_five&select_time=1")
        self.client.post("/shifts/simulate?scenario=after_five")
        self.client.post("/shifts/clock-out?scenario=after_five")
        self.client.post("/logout?scenario=after_five")
        self.client.post("/login?scenario=after_five", data={"account": "berlin"})

        # Ana's 17:05 remains the same instant, which is 16:05 for Luca.
        overview = self.client.get("/?scenario=after_five").get_data(as_text=True)
        self.assertIn("16:05", overview)
        shift = self.client.get("/shifts?scenario=after_five").get_data(as_text=True)
        self.assertIn("<strong>16:05</strong>", shift)
        planner = self.client.get("/planner?scenario=after_five").get_data(as_text=True)
        self.assertIn("16:05 CET", planner)
        handoff = self.client.get("/handoff?scenario=after_five").get_data(as_text=True)
        self.assertIn("16:05 CET", handoff)
        state = self.client.get("/messages/api/state?scenario=after_five").get_json()
        self.assertTrue(state["viewer"]["clock"].startswith("16:05"))
        self.assertTrue(next(p for p in state["team_statuses"] if p["key"] == "cluj")["clocked_off"])
        result = self.client.post(
            "/messages/api/send?scenario=after_five",
            json={"sender": "berlin", "recipient": "cluj", "body": "Review tomorrow", "decision": "standard"},
        ).get_json()
        self.assertEqual(result["action"], "held")

        self.client.post("/logout?scenario=after_five")
        self.client.post("/login?scenario=after_five", data={"account": "cluj"})
        shift = self.client.get("/shifts?scenario=after_five").get_data(as_text=True)
        self.assertIn("<strong>17:05</strong>", shift)
        self.assertIn(">Clock in</button>", shift)
        self.client.get("/?scenario=morning&select_time=1")
        self.client.post("/shifts/clock-in?scenario=morning")
        state = self.client.get("/messages/api/state?scenario=morning").get_json()
        self.assertEqual(len(state["digest_messages"]), 1)

    def test_reselecting_a_scenario_uses_current_persons_schedule(self):
        self.client.get("/?scenario=after_five&select_time=1")
        self.client.post("/logout?scenario=after_five")
        self.client.post("/login?scenario=after_five", data={"account": "berlin"})
        page = self.client.get("/?scenario=after_five&select_time=1").get_data(as_text=True)
        self.assertIn("17:05", page)
        with self.client.session_transaction() as state:
            self.assertEqual(state["demo_anchor"], "berlin")

    def test_real_time_mode_is_shared_and_demo_mode_can_be_restored(self):
        page = self.client.get("/?scenario=real").get_data(as_text=True)
        self.assertIn("Real-time workday", page)
        self.assertIn('scenario=planning&amp;select_time=1', page)
        for path in ("/planner?scenario=real", "/shifts?scenario=real", "/messages?scenario=real"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"scenario=real", response.data)
        self.assertEqual(self.client.post("/shifts/simulate?scenario=real").status_code, 400)
        with self.client.session_transaction() as state:
            self.assertEqual(state["demo_phase"], "real")
        page = self.client.get("/?scenario=planning").get_data(as_text=True)
        self.assertIn("Simulated workday", page)
        self.assertIn("15:55", page)
        self.client.post("/shifts/clock-in?scenario=planning")
        response = self.client.post("/shifts/simulate?scenario=after_five", follow_redirects=True)
        self.assertIn("17:05", response.get_data(as_text=True))

    def test_simulation_advances_clock_and_preserves_overtime(self):
        self.client.get("/?scenario=planning")
        self.client.post("/shifts/clock-in?scenario=planning")
        response = self.client.post("/shifts/simulate?scenario=after_five", follow_redirects=True)
        self.assertIn("17:05", response.get_data(as_text=True))
        self.assertIn("Private in-app reminder", response.get_data(as_text=True))
        response = self.client.post("/shifts/clock-out?scenario=after_five", follow_redirects=True)
        self.assertIn("Clocked out at 17:05", response.get_data(as_text=True))
        self.assertIn("Overtime stays at 5 min", response.get_data(as_text=True))
        self.assertIn("17:05", self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.client.get("/messages").status_code, 200)
        with self.client.session_transaction() as state:
            self.assertEqual(state["demo_phase"], "after_five")
            self.assertEqual(state["shift_overtime_minutes"], 5)
        self.client.post("/demo/reset")
        with self.client.session_transaction() as state:
            self.assertEqual(state["demo_phase"], "planning")
            self.assertNotIn("shift_overtime_minutes", state)

    def test_selected_clock_follows_navigation_and_reset_clears_state(self):
        overview = self.client.get("/?scenario=after_five")
        self.assertIn("17:05", overview.get_data(as_text=True))
        self.assertIn("5 min", self.client.get("/shifts").get_data(as_text=True))
        self.assertIn("scenario=after_five", self.client.get("/planner").get_data(as_text=True))
        self.assertEqual(self.client.get("/messages").status_code, 200)
        with self.client.session_transaction() as state:
            state["focus_enabled"] = True
            state["shift_clocked_out"] = True
        MessageStore(self.db_path).set_clocked_off("cluj", True)
        import_sample_calendar("maya_london", db_path=self.planner_path)
        self.assertEqual(len(list_calendars(self.planner_path)), 9)
        response = self.client.post("/demo/reset", follow_redirects=True)
        self.assertIn("15:55", response.get_data(as_text=True))
        self.assertFalse(MessageStore(self.db_path).is_clocked_off("cluj"))
        self.assertEqual(len(list_calendars(self.planner_path)), 8)
        with self.client.session_transaction() as state:
            self.assertEqual(state["account"], "cluj")
            self.assertEqual(state["demo_phase"], "planning")
            self.assertNotIn("focus_enabled", state)
            self.assertNotIn("shift_clocked_out", state)
        self.assertEqual(self.client.get("/messages").status_code, 200)
        self.assertEqual(self.client.get("/handoff").status_code, 200)

    def test_romania_great_union_day_reflects_across_overview_shifts_planner_messages_handoff(self):
        # 1. Ana (Cluj-Napoca) selects Romania national holiday (1 Dec 2026)
        overview_ana = self.client.get("/?scenario=holiday_ro&select_time=1").get_data(as_text=True)
        self.assertIn("Tuesday, 01 December 2026", overview_ana)
        self.assertIn("Great Union Day (Romania)", overview_ana)
        self.assertIn("Ana, Radu off for Great Union Day (Romania)", overview_ana)
        self.assertIn("Wed 02 Dec at 09:00 EET", overview_ana)

        # 2. Ana's Shift page reflects the public holiday
        shift_ana = self.client.get("/shifts?scenario=holiday_ro").get_data(as_text=True)
        self.assertIn("Public holiday · Great Union Day (Romania)", shift_ana)
        self.assertIn("National holiday — Off duty", shift_ana)

        # 3. Planner blocks all-8 meeting due to Romania holiday, then finds slots when excluding Ana & Radu
        planner_all = self.client.get("/planner?scenario=holiday_ro").get_data(as_text=True)
        self.assertIn("No slot available", planner_all)
        self.assertIn("Great Union Day (Romania)", planner_all)
        self.assertIn("Off on holiday:", planner_all)
        self.assertIn("Find slots with working team (6)", planner_all)

        planner_working = self.client.post(
            "/planner/filter?scenario=holiday_ro",
            data={
                "scenario": "holiday_ro",
                "calendars": ["berlin", "new_york", "dublin", "amsterdam", "sao_paulo", "toronto"],
                "duration": "30",
                "search_scope": "after_clock",
            },
            follow_redirects=True,
        ).get_data(as_text=True)
        self.assertIn("Recommended meeting", planner_working)
        self.assertIn("15:00–15:30 CET", planner_working)
        self.assertIn("09:00–09:30 EST", planner_working)

        # 4. Switch to Luca (Berlin) — normal working day for Berlin & New York, holiday for Cluj-Napoca
        self.client.post("/logout?scenario=holiday_ro")
        self.client.post("/login?scenario=holiday_ro", data={"account": "berlin"})
        shift_luca = self.client.get("/shifts?scenario=holiday_ro").get_data(as_text=True)
        self.assertNotIn("National holiday — Off duty", shift_luca)
        self.assertIn("Within scheduled hours", shift_luca)

        # Messages: Luca -> Sam delivers immediately; Luca -> Ana or Radu is intercepted for Great Union Day
        to_sam = self.client.post(
            "/messages/api/send?scenario=holiday_ro",
            json={"recipient": "new_york", "body": "Checking staging metrics with you today."},
        ).get_json()
        self.assertEqual(to_sam["action"], "delivered")

        to_ana = self.client.post(
            "/messages/api/send?scenario=holiday_ro",
            json={"recipient": "cluj", "body": "Non-urgent PR feedback for tomorrow."},
        ).get_json()
        self.assertEqual(to_ana["action"], "ask_urgency")
        self.assertIn("Great Union Day (Romania)", to_ana["pending"]["prompt_text"])
        self.assertIn("Wed 02 Dec · 09:00 EET", to_ana["pending"]["prompt_text"])

        to_radu = self.client.post(
            "/messages/api/send?scenario=holiday_ro",
            json={"recipient": "cluj_radu", "body": "CSS token review whenever you return.", "decision": "standard"},
        ).get_json()
        self.assertEqual(to_radu["action"], "held")

        # 5. Handoff shows Dec 1 cross-office holiday coverage updates
        self.client.post("/logout?scenario=holiday_ro")
        self.client.post("/login?scenario=holiday_ro", data={"account": "cluj"})
        handoff_dec1 = self.client.get("/handoff?scenario=holiday_ro").get_data(as_text=True)
        self.assertIn("Berlin and Dublin are covering EU backend on-call", handoff_dec1)

    def test_calendar_date_picker_us_thanksgiving_and_weekend_across_pages(self):
        # 1. Pick Thursday, 26 Nov 2026 (US Thanksgiving): Sam (NY) off, Priya (Toronto) & EU working!
        overview_tg = self.client.get("/?date=2026-11-26&scenario=overlap&select_time=1").get_data(as_text=True)
        self.assertIn("Thursday, 26 November 2026", overview_tg)
        self.assertIn("Thanksgiving Day (United States)", overview_tg)
        self.assertIn("Sam off for Thanksgiving Day (United States)", overview_tg)

        # Messages: Ana -> Priya (Toronto, EST) delivers immediately; Ana -> Sam (NY, EST) is held for Thanksgiving!
        to_priya = self.client.post(
            "/messages/api/send",
            json={"recipient": "toronto", "body": "Checking North America alert coverage."},
        ).get_json()
        self.assertEqual(to_priya["action"], "delivered")

        to_sam = self.client.post(
            "/messages/api/send",
            json={"recipient": "new_york", "body": "Capacity report ready for Friday."},
        ).get_json()
        self.assertEqual(to_sam["action"], "ask_urgency")
        self.assertIn("Thanksgiving Day (United States)", to_sam["pending"]["prompt_text"])
        self.assertIn("Fri 27 Nov · 09:00 EST", to_sam["pending"]["prompt_text"])

        # Planner: blocked with Sam selected, open when excluding Sam; Handoff shows Nov 26 updates
        planner_tg = self.client.get("/planner").get_data(as_text=True)
        self.assertIn("No slot available", planner_tg)
        self.assertIn("Thanksgiving Day (United States)", planner_tg)
        self.assertIn("Black Friday load-test prep", planner_tg)

        handoff_tg = self.client.get("/handoff").get_data(as_text=True)
        self.assertIn("Toronto is covering North America SRE", handoff_tg)

        # 2. Switch calendar date right inside Planner to Saturday, 12 Dec 2026 (Weekend)
        planner_wknd = self.client.post(
            "/planner/filter",
            data={
                "plan_date": "2026-12-12",
                "calendars": ["cluj", "berlin", "new_york"],
                "duration": "30",
                "search_scope": "after_clock",
            },
            follow_redirects=True,
        ).get_data(as_text=True)
        self.assertIn("Saturday, 12 December 2026", planner_wknd)
        self.assertIn("No slot available", planner_wknd)
        self.assertIn("Weekend (Saturday)", planner_wknd)

        # Overview, Shifts, and Messages all reflect Saturday weekend & skip to Monday 14 Dec!
        overview_wknd = self.client.get("/").get_data(as_text=True)
        self.assertIn("Weekend · Off duty", overview_wknd)
        self.assertIn("Mon 14 Dec at 09:00 EET", overview_wknd)

        shift_wknd = self.client.get("/shifts").get_data(as_text=True)
        self.assertIn("Weekend (Saturday)", shift_wknd)

        to_luca_wknd = self.client.post(
            "/messages/api/send",
            json={"recipient": "berlin", "body": "Monday planning note."},
        ).get_json()
        self.assertEqual(to_luca_wknd["action"], "ask_urgency")
        self.assertIn("Weekend (Saturday)", to_luca_wknd["pending"]["prompt_text"])
        self.assertIn("Mon 14 Dec · 09:00 CET", to_luca_wknd["pending"]["prompt_text"])


if __name__ == "__main__":
    unittest.main()
