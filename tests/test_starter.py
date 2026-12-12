import unittest
from datetime import datetime, timezone

from app import app
from core.demo import get_snapshot, make_overview


class SharedTimeTests(unittest.TestCase):
    def test_same_instant_across_three_cities(self):
        view = make_overview(get_snapshot("overlap"))
        self.assertEqual([r["clock"] for r in view["rows"]], ["16:30", "15:30", "09:30"])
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
