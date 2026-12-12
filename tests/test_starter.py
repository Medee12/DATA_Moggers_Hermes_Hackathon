import unittest
from datetime import datetime, timezone

from app import app
from core.demo import get_snapshot, make_overview


class SharedTimeTests(unittest.TestCase):
    def test_same_instant_across_three_cities(self):
        view = make_overview(get_snapshot("overlap"))
        self.assertEqual(
            [r["clock"] for r in view["rows"]],
            ["16:30", "15:30", "09:30", "16:30", "14:30", "15:30", "11:30", "09:30"],
        )
        self.assertEqual(view["overlap_label"], "16:00–17:00")
        self.assertTrue(view["in_overlap"])

    def test_shift_end_belongs_to_quiet_time(self):
        view = make_overview(datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc))
        self.assertFalse(view["in_overlap"])
        self.assertFalse(view["rows"][0]["on_shift"])

    def test_unequal_dst_transition_dates(self):
        # New York has begun summer time; Cluj and Berlin have not.
        view = make_overview(datetime(2026, 3, 18, 14, 30, tzinfo=timezone.utc))
        self.assertEqual(view["rows"][2]["clock"], "10:30")
        self.assertEqual(view["overlap_label"], "15:00–17:00")


class PageTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.client.post("/login", data={"account": "cluj"})

    def test_select_accounts_and_sign_out(self):
        guest = app.test_client()
        for path in ("/", "/shifts", "/planner", "/messages", "/handoff"):
            self.assertEqual(guest.get(path).status_code, 302)
        self.assertIn(b"Choose a demo account", guest.get("/login").data)
        self.assertEqual(guest.post("/login", data={"account": "unknown"}).status_code, 400)
        for key, city, clock, window, remaining in (
            ("cluj", "Cluj-Napoca", "16:30", "16:00–17:00", 30),
            ("berlin", "Berlin", "15:30", "15:00–16:00", 90),
            ("new_york", "New York", "09:30", "09:00–10:00", 450),
            ("cluj_radu", "Cluj-Napoca", "16:30", "16:00–17:00", 30),
            ("dublin", "Dublin", "14:30", "14:00–15:00", 150),
            ("amsterdam", "Amsterdam", "15:30", "15:00–16:00", 90),
            ("sao_paulo", "São Paulo", "11:30", "11:00–12:00", 330),
            ("toronto", "Toronto", "09:30", "09:00–10:00", 450),
        ):
            page = guest.post("/login", data={"account": key}, follow_redirects=True)
            self.assertIn(f'Timeline in {city} time. The vertical line marks {clock}', page.get_data(as_text=True))
            self.assertIn(window.encode(), page.data)
            self.assertIn(f"{remaining} minutes until".encode(), page.data)
            self.assertIn(f"<strong>{remaining} min</strong>".encode(), guest.get("/shifts").data)
            guest.post("/logout")
            self.assertEqual(guest.get("/").status_code, 302)

    def test_every_registered_page_preserves_the_snapshot(self):
        for path in ("/", "/shifts", "/planner", "/messages", "/handoff"):
            with self.subTest(path=path):
                page = self.client.get(path + "?scenario=closing")
                self.assertEqual(page.status_code, 200)
                self.assertIn(b'/planner?scenario=closing', page.data)
                self.assertIn(b'aria-current="page"', page.data)

    def test_demo_scenario_switch(self):
        self.assertIn(b"5 minutes until", self.client.get("/?scenario=closing").data)
        self.assertIn(b"20 minutes past", self.client.get("/?scenario=overtime").data)
        self.assertIn(b"Hold until Thu 09:00", self.client.get("/messages?scenario=overtime").data)
        self.assertIn(b"30 minutes until", self.client.get("/?scenario=unknown").data)


if __name__ == "__main__":
    unittest.main()
