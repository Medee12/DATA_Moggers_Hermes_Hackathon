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
        self.assertEqual(len(list_calendars(self.planner_path)), 4)
        response = self.client.post("/demo/reset", follow_redirects=True)
        self.assertIn("15:55", response.get_data(as_text=True))
        self.assertFalse(MessageStore(self.db_path).is_clocked_off("cluj"))
        self.assertEqual(len(list_calendars(self.planner_path)), 3)
        with self.client.session_transaction() as state:
            self.assertEqual(state["account"], "cluj")
            self.assertEqual(state["demo_phase"], "planning")
            self.assertNotIn("focus_enabled", state)
            self.assertNotIn("shift_clocked_out", state)
        self.assertEqual(self.client.get("/messages").status_code, 200)
        self.assertEqual(self.client.get("/handoff").status_code, 200)


if __name__ == "__main__":
    unittest.main()
