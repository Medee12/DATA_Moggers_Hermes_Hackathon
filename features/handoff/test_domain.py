import unittest
from datetime import datetime, timedelta, timezone
from features.handoff.domain import get_digest, acknowledge_handoff, UPDATES


class TestHandoffDomain(unittest.TestCase):
    def test_digest_window_filters_correctly(self):
        # Snapshot at 14:30 UTC on Dec 9
        snapshot = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
        digest = get_digest(snapshot)
        
        # Should include:
        # id 1: Dec 8, 16:45 (within 24h)
        # id 2: Dec 9, 00:15 (within 24h)
        # id 3: Dec 9, 14:15 (within 24h)
        
        # Should exclude:
        # id 4: Dec 7, 09:00 (stale)
        # id 5: Dec 9, 16:05 (future)
        
        ids = {item["id"] for item in digest}
        self.assertIn(1, ids)
        self.assertIn(2, ids)
        self.assertIn(3, ids)
        self.assertNotIn(4, ids)
        self.assertNotIn(5, ids)
        self.assertEqual(len(digest), 3)

    def test_digest_sorting(self):
        snapshot = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
        digest = get_digest(snapshot)
        
        # Most recent first
        self.assertEqual(digest[0]["id"], 3) # 14:15
        self.assertEqual(digest[1]["id"], 2) # 00:15
        self.assertEqual(digest[2]["id"], 1) # 16:45 (prev day)

    def test_acknowledge_handoff_idempotent(self):
        acks = set()
        acks = acknowledge_handoff(acks, 1)
        self.assertEqual(acks, {1})
        
        # Repeating should not change the set
        acks = acknowledge_handoff(acks, 1)
        self.assertEqual(acks, {1})
        
        acks = acknowledge_handoff(acks, 2)
        self.assertEqual(acks, {1, 2})

    def test_digest_edge_cases(self):
        # Exactly on the start boundary (24h ago)
        snapshot = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
        # Create a temporary list of updates for this test if needed, 
        # but using the fixed UPDATES is fine if we check the boundaries.
        
        # Update 1 is at 16:45 on Dec 8. 
        # If snapshot is 16:45 on Dec 9, it should be included.
        snapshot_exact = datetime(2026, 12, 9, 16, 45, tzinfo=timezone.utc)
        digest = get_digest(snapshot_exact)
        ids = {item["id"] for item in digest}
        self.assertIn(1, ids)
        
        # If snapshot is 16:45:01 on Dec 10, it should be excluded.
        snapshot_stale = datetime(2026, 12, 10, 16, 45, 1, tzinfo=timezone.utc)
        digest = get_digest(snapshot_stale)
        ids = {item["id"] for item in digest}
        self.assertNotIn(1, ids)


if __name__ == "__main__":
    unittest.main()
