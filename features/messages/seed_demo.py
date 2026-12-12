r"""Seed SQLite with demo employees and sample held/urgent messages.

Usage:
    .\.venv\Scripts\python.exe -m features.messages.seed_demo
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from core.demo import TEAMS, Team, get_snapshot
from features.messages.domain import DEMO_NAMES, evaluate_send, resolve_pending_send
from features.messages.store import MessageStore, default_db_path

DEMO_EMPLOYEES: list[tuple[Team, str, bool]] = [
    (team, DEMO_NAMES[team.key], team.key == "cluj")
    for team in TEAMS
]


def seed_demo_data(
    db_path: str | Path | None = None,
    reference_moment: datetime | None = None,
) -> MessageStore:
    """Populate SQLite with demo employees across time zones and sample messages."""
    now = reference_moment or get_snapshot("overlap")
    store = MessageStore(db_path or default_db_path())
    store.reset_messages()
    store.replace_employees(DEMO_EMPLOYEES, reference_moment=now)

    teams_by_key = {t.key: t for t in store.get_team_directory()}
    names = store.get_team_names()

    samples = [
        (
            "seed-held-1",
            "berlin",
            "cluj",
            "Updated the rollout checklist — no rush until your morning shift.",
            False,
        ),
        (
            "seed-held-2",
            "new_york",
            "cluj",
            "Staging latency metrics look green after today's EU deploy.",
            False,
        ),
        (
            "seed-urgent-1",
            "new_york",
            "cluj",
            "Checkout service returning 503 for EU customers — needs immediate check.",
            True,
        ),
    ]

    for msg_id, sender_key, recipient_key, body, is_urgent in samples:
        evaluated = evaluate_send(
            sender_key,
            recipient_key,
            body,
            now,
            msg_id,
            recipient_clocked_off=store.is_clocked_off(recipient_key),
            teams_by_key=teams_by_key,
            names_by_key=names,
        )
        if evaluated["action"] == "ask_urgency":
            finalized = resolve_pending_send(evaluated["pending"], is_urgent=is_urgent)
        else:
            finalized = evaluated["message"]
        store.add_message(finalized)

    return store


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Golden Hour SQLite demo data")
    parser.add_argument("--db", default="", help="Optional path to SQLite database file")
    parser.add_argument("--live", action="store_true", help="Compute shift timestamps using live UTC time")
    args = parser.parse_args()

    ref = datetime.now(timezone.utc) if args.live else None
    store = seed_demo_data(db_path=args.db or None, reference_moment=ref)

    print(f"Seeded SQLite database: {store.db_path}")
    print("\nEmployees:")
    for emp in store.get_employee_statuses().values():
        state = f"Clocked off until {emp['next_shift_label']}" if emp["clocked_off"] else "Clocked in"
        print(f"  - {emp['name']} ({emp['city']}): {state}")

    print("\nMessages:")
    for status in ("held", "delivered", "digest"):
        items = store.list_messages(status=status)
        print(f"  - {status}: {len(items)} item(s)")
        for item in items:
            tag = " [URGENT]" if item["urgent"] else ""
            print(f"      * {item['sender_name']} -> {item['recipient_name']}{tag}: {item['body']}")


if __name__ == "__main__":
    main()
