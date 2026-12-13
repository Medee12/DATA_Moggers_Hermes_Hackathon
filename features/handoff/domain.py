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
    owner_city: str = ""


# Engineering handoff updates for the demo workday: Wednesday, 9 December 2026.
# Demo snapshots fall between 13:55 and 15:20 UTC on that day (plus Thu 07:00 UTC morning).
UPDATES = (
    Update(
        id=1,
        owner="Ana",
        owner_city="Cluj-Napoca",
        fact="Deployed payments-api v2.4.1 to EU staging; p95 checkout latency dropped from 420ms to 185ms.",
        next_action="Verify Stripe webhook retry metrics after overnight traffic before promoting to production.",
        timestamp_utc=datetime(2026, 12, 8, 16, 45, tzinfo=timezone.utc),
    ),
    Update(
        id=2,
        owner="Luca",
        owner_city="Berlin",
        fact="Rotated TLS certificates and rolled out the zero-downtime patch on the EU Kubernetes ingress gateway.",
        next_action="Confirm all 6 ingress pods report healthy in Grafana before the afternoon release.",
        timestamp_utc=datetime(2026, 12, 9, 0, 15, tzinfo=timezone.utc),
    ),
    Update(
        id=6,
        owner="Radu",
        owner_city="Cluj-Napoca",
        fact="Merged PR #418 virtualizing the team schedule grid; Lighthouse performance score is now 97.",
        next_action="Run the Safari cross-browser smoke suite before tagging the frontend release.",
        timestamp_utc=datetime(2026, 12, 9, 11, 20, tzinfo=timezone.utc),
    ),
    Update(
        id=7,
        owner="Nora",
        owner_city="Dublin",
        fact="Completed Terraform dry run for eu-west-1 autoscaling nodes with zero destructive diffs.",
        next_action="Apply the staging plan once Luca signs off on ingress health checks.",
        timestamp_utc=datetime(2026, 12, 9, 12, 40, tzinfo=timezone.utc),
    ),
    Update(
        id=8,
        owner="Daan",
        owner_city="Amsterdam",
        fact="Published updated empty-state and alert components in the Figma design system (v3.2).",
        next_action="Pair with Radu tomorrow morning to verify token names match the CSS variables.",
        timestamp_utc=datetime(2026, 12, 9, 13, 10, tzinfo=timezone.utc),
    ),
    Update(
        id=9,
        owner="Mateo",
        owner_city="São Paulo",
        fact="Backfilled the nightly analytics warehouse partition after a schema update on event_logs.",
        next_action="Spot-check the retention dashboard once the hourly dbt run completes.",
        timestamp_utc=datetime(2026, 12, 9, 13, 50, tzinfo=timezone.utc),
    ),
    Update(
        id=10,
        owner="Priya",
        owner_city="Toronto",
        fact="Completed CVE sweep for v2.4 dependencies and pinned urllib3 to 2.2.3 across all services.",
        next_action="Sign off on the release security checklist once the CI build turns green.",
        timestamp_utc=datetime(2026, 12, 9, 14, 5, tzinfo=timezone.utc),
    ),
    Update(
        id=3,
        owner="Sam",
        owner_city="New York",
        fact="API gateway and Datadog synthetics both logged a 12-second 502 spike on /v2/auth/token.",
        next_action="Check whether the us-east-1 Redis primary triggered a failover during the same window.",
        timestamp_utc=datetime(2026, 12, 9, 14, 15, tzinfo=timezone.utc),
    ),
    # Stale entry (more than 24h before 14:30 UTC on Dec 9)
    Update(
        id=4,
        owner="Ana",
        owner_city="Cluj-Napoca",
        fact="Archived Q3 sprint retros and updated the backend onboarding runbook.",
        next_action="None.",
        timestamp_utc=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc),
    ),
    # Future entry (after 15:20 UTC on Dec 9)
    Update(
        id=5,
        owner="Luca",
        owner_city="Berlin",
        fact="Completed end-of-day CI cache cleanup and tagged release candidate rc-2.4.2.",
        next_action="Hand over deployment monitoring to the Americas on-call rotation.",
        timestamp_utc=datetime(2026, 12, 9, 16, 5, tzinfo=timezone.utc),
    ),
    # Romania Great Union Day (Tuesday, 1 Dec 2026) cross-office coverage handoffs
    Update(
        id=11,
        owner="Luca",
        owner_city="Berlin",
        fact="Cluj-Napoca office is off today for Great Union Day (Romania); Berlin and Dublin are covering EU backend on-call.",
        next_action="Queue non-urgent Romania PR reviews for Wednesday 2 Dec when Ana and Radu return.",
        timestamp_utc=datetime(2026, 12, 1, 9, 15, tzinfo=timezone.utc),
    ),
    Update(
        id=12,
        owner="Nora",
        owner_city="Dublin",
        fact="Completed eu-west-1 Kubernetes patch window with zero customer impact during Romania holiday coverage.",
        next_action="Hand over afternoon alert monitoring to Sam (New York) and Priya (Toronto).",
        timestamp_utc=datetime(2026, 12, 1, 13, 30, tzinfo=timezone.utc),
    ),
    # US Thanksgiving Day (Thursday, 26 Nov 2026) cross-office coverage handoffs
    Update(
        id=13,
        owner="Ana",
        owner_city="Cluj-Napoca",
        fact="Completed Black Friday load test on payments-api (3x peak traffic) with p99 latency under 240ms.",
        next_action="Share capacity report with Sam on Friday morning once US Thanksgiving ends.",
        timestamp_utc=datetime(2026, 11, 26, 11, 30, tzinfo=timezone.utc),
    ),
    Update(
        id=14,
        owner="Priya",
        owner_city="Toronto",
        fact="New York is off today for Thanksgiving Day (United States); Toronto is covering North America SRE & security alerts.",
        next_action="Hand back us-east-1 primary on-call rotation to Sam on Friday 27 Nov at 09:00 EST.",
        timestamp_utc=datetime(2026, 11, 26, 14, 10, tzinfo=timezone.utc),
    ),
)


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
                "owner_city": update.owner_city,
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
