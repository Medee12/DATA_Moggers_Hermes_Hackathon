"""Handoff and 24-hour digest logic for Golden Hour."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class Update:
    id: int
    owner: str
    fact: str
    next_action: str
    timestamp_utc: datetime


# Fictional engineering updates for the demo day: Wednesday, 9 December 2026.
# The demo snapshots are between 14:30 and 15:20 UTC on that day.
UPDATES = (
    Update(
        id=1,
        owner="Ana",
        fact="Turbine B cooling cycle completed without vibration.",
        next_action="Review sensor logs for any thermal drift.",
        timestamp_utc=datetime(2026, 12, 8, 16, 45, tzinfo=timezone.utc),
    ),
    Update(
        id=2,
        owner="Luca",
        fact="Security patch applied to the regional gateway.",
        next_action="Confirm all nodes reported 'Ready' after restart.",
        timestamp_utc=datetime(2026, 12, 9, 0, 15, tzinfo=timezone.utc),
    ),
    # Stale entry (more than 24h before 14:30 on Dec 9)
    Update(
        id=4,
        owner="Ana",
        fact="Weekly inventory of spare parts uploaded.",
        next_action="None.",
        timestamp_utc=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc),
    ),
    # Future entry (after 15:20 on Dec 9)
    Update(
        id=5,
        owner="Luca",
        fact="End of shift routine cleanup completed.",
        next_action="Hand over to New York team.",
        timestamp_utc=datetime(2026, 12, 9, 16, 5, tzinfo=timezone.utc),
    ),
)

# A separate fictional case, sent only after the user reviews a final report.
FACTORY_CASE = {
    "title": "Temperature sensor incident",
    "incident": "The temperature sensor sent intermittent readings.",
    "cause": "A cable check confirmed a loose connector.",
    "next_action": "Luca secures the connector, repeats the test and shares the result with the receiving company.",
    "responsibility": "Luca carries out the repair and retest. Ana follows up on validation.",
}


def get_digest(snapshot_utc: datetime) -> list[dict]:
    """Select updates from the 24 hours ending at the snapshot."""
    start_window = snapshot_utc - timedelta(hours=24)
    
    digest = []
    for update in UPDATES:
        if start_window <= update.timestamp_utc <= snapshot_utc:
            digest.append({
                "id": update.id,
                "owner": update.owner,
                "fact": update.fact,
                "next_action": update.next_action,
                "timestamp": update.timestamp_utc,
                "timestamp_iso": update.timestamp_utc.isoformat(),
            })
    
    # Sort by most recent first
    digest.sort(key=lambda x: x["timestamp"], reverse=True)
    return digest


def acknowledge_handoff(acknowledged_ids: set[int], update_id: int) -> set[int]:
    """Add an update ID to the set of acknowledged handoffs. Safe to repeat."""
    if update_id is not None:
        acknowledged_ids.add(update_id)
    return acknowledged_ids
