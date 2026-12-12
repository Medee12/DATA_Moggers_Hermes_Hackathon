"""Domain rules for Golden Hour quiet message delivery and Teams off-hours filtering."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.demo import HOME, TEAMS, Team, local_shift

DEMO_NAMES = {"cluj": "Ana", "berlin": "Luca", "new_york": "Sam"}
TEAMS_BY_KEY = {team.key: team for team in TEAMS}

MESSAGE_FIXTURES = (
    {
        "id": "email",
        "title": "Test results",
        "channel": "Email",
        "priority": "routine",
        "sender": "CI Pipeline",
        "summary": "Nightly test suite passed on branch main.",
    },
    {
        "id": "teams",
        "title": "Handoff notes",
        "channel": "Teams",
        "priority": "routine",
        "sender": "Luca · Berlin",
        "summary": "Left rollout notes for tomorrow's morning check-in.",
    },
    {
        "id": "urgent",
        "title": "Service outage",
        "channel": "Teams",
        "priority": "urgent",
        "sender": "On-call · Berlin",
        "summary": "Checkout webhook returning 503; immediate triage requested.",
    },
)
FIXTURE_IDS = tuple(item["id"] for item in MESSAGE_FIXTURES)
FIXTURES_BY_ID = {item["id"]: item for item in MESSAGE_FIXTURES}


def is_on_shift(team: Team, moment: datetime) -> bool:
    """Return True when moment falls inside the team's local work window."""
    start, end = local_shift(team, moment)
    return start <= moment < end


def next_shift_start(team: Team, moment: datetime) -> datetime:
    """Return the start of the team's next scheduled local shift."""
    zone = ZoneInfo(team.zone)
    local_now = moment.astimezone(zone)
    today_start, _ = local_shift(team, moment)
    if local_now < today_start:
        return today_start
    tomorrow = local_now.date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(team.start_hour), zone)


def format_local_moment(moment: datetime, team: Team) -> str:
    """Format an aware instant in the given team's local timezone."""
    local_dt = moment.astimezone(ZoneInfo(team.zone))
    return f"{local_dt:%a %d %b · %H:%M} {local_dt.tzname()}"


def send_fixture(status_map: dict[str, str], fixture_id: str, now: datetime,
                 recipient_team: Team = HOME, clocked_out: bool = False) -> dict[str, str]:
    """Apply quiet-delivery rules to a fixture and return an updated status map."""
    if fixture_id not in FIXTURES_BY_ID:
        raise ValueError(f"Unknown message fixture: {fixture_id}")

    updated = dict(status_map)
    if updated.get(fixture_id) in ("queued", "morning", "immediate"):
        return updated

    fixture = FIXTURES_BY_ID[fixture_id]
    if fixture["priority"] == "urgent" or (is_on_shift(recipient_team, now) and not clocked_out):
        updated[fixture_id] = "immediate"
    else:
        updated[fixture_id] = "queued"
    return updated


def release_morning_batch(status_map: dict[str, str]) -> dict[str, str]:
    """Move all queued fixture messages into the morning inbox once."""
    return {
        fid: ("morning" if status == "queued" else status)
        for fid, status in status_map.items()
        if fid in FIXTURES_BY_ID
    }


def summarize_statuses(status_map: dict[str, str]) -> dict[str, object]:
    """Return ordered fixture lists by status plus summary counters."""
    queued = [FIXTURES_BY_ID[fid] for fid in FIXTURE_IDS if status_map.get(fid) == "queued"]
    morning = [FIXTURES_BY_ID[fid] for fid in FIXTURE_IDS if status_map.get(fid) == "morning"]
    immediate = [FIXTURES_BY_ID[fid] for fid in FIXTURE_IDS if status_map.get(fid) == "immediate"]
    return {
        "queued": queued,
        "morning": morning,
        "immediate": immediate,
        "avoided_count": len(queued) + len(morning),
        "immediate_count": len(immediate),
    }


def evaluate_teams_send(sender_key: str, recipient_key: str, body: str,
                        now: datetime, message_id: str,
                        recipient_clocked_out: bool = False) -> dict[str, object]:
    """Filter an outgoing Teams message against the receiver's schedule or clock-out state.

    If the receiver is on shift and has not clocked out, deliver immediately.
    Otherwise, return a confirmation prompt asking the sender whether it is urgent.
    """
    if sender_key not in TEAMS_BY_KEY:
        raise ValueError(f"Unknown sender team: {sender_key}")
    if recipient_key not in TEAMS_BY_KEY:
        raise ValueError(f"Unknown recipient team: {recipient_key}")

    text = body.strip()
    if not text:
        raise ValueError("Enter a Teams message before sending.")

    sender = TEAMS_BY_KEY[sender_key]
    recipient = TEAMS_BY_KEY[recipient_key]
    start, end = local_shift(recipient, now)
    recipient_zone = ZoneInfo(recipient.zone)
    local_now = now.astimezone(recipient_zone)
    next_start = next_shift_start(recipient, now)
    next_window_label = format_local_moment(next_start, recipient)
    on_shift_now = start <= now < end
    available = on_shift_now and not recipient_clocked_out

    off_work_reason = (
        "clocked off work in-app"
        if recipient_clocked_out and on_shift_now
        else f"outside their {start:%H:%M}–{end:%H:%M} {local_now.tzname()} work schedule"
    )

    base = {
        "id": message_id,
        "sender_key": sender_key,
        "sender_name": DEMO_NAMES[sender_key],
        "sender_city": sender.city,
        "recipient_key": recipient_key,
        "recipient_name": DEMO_NAMES[recipient_key],
        "recipient_city": recipient.city,
        "body": text,
        "sent_local_label": format_local_moment(now, recipient),
        "recipient_local_clock": f"{local_now:%H:%M} {local_now.tzname()}",
        "shift_label": f"{start:%H:%M}–{end:%H:%M} {local_now.tzname()}",
        "off_work_reason": off_work_reason,
        "next_window_label": next_window_label,
        "next_window_iso": next_start.isoformat(),
    }

    if available:
        return {
            "action": "deliver_now",
            "message": {
                **base,
                "status": "immediate",
                "urgent": False,
                "off_work": False,
                "delivery_note": (
                    f"Delivered immediately — {base['recipient_name']} is on shift "
                    f"({base['shift_label']})."
                ),
            },
        }

    return {
        "action": "ask_urgency",
        "pending": base,
    }


def resolve_pending_teams(pending: dict[str, object], is_urgent: bool) -> dict[str, object]:
    """Finalize a filtered off-hours Teams message after sender confirmation."""
    if is_urgent:
        return {
            **pending,
            "status": "immediate",
            "urgent": True,
            "off_work": True,
            "delivery_note": (
                f"Urgent override — {pending['recipient_name']} received a notification "
                f"despite being off work."
            ),
        }

    return {
        **pending,
        "status": "queued",
        "urgent": False,
        "off_work": True,
        "delivery_note": f"Held until {pending['next_window_label']}.",
    }


def release_custom_morning_messages(messages: list[dict[str, object]],
                                    now: datetime | None = None,
                                    force_release: bool = False) -> list[dict[str, object]]:
    """Release queued custom Teams messages once the next work window begins."""
    released: list[dict[str, object]] = []
    for item in messages:
        updated = dict(item)
        if updated.get("status") == "queued":
            should_release = force_release
            if not should_release and now is not None and updated.get("next_window_iso"):
                window_start = datetime.fromisoformat(str(updated["next_window_iso"]))
                should_release = now >= window_start
            if should_release:
                updated["status"] = "morning"
                updated["delivery_note"] = (
                    f"Delivered at start of work window ({updated['next_window_label']})."
                )
        released.append(updated)
    return released
