"""Domain rules for Golden Hour in-app messaging, off-hours hold, and Break-Glass override."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.demo import TEAMS, Team, local_shift

DEMO_NAMES = {"cluj": "Ana", "berlin": "Luca", "new_york": "Sam"}
TEAMS_BY_KEY = {team.key: team for team in TEAMS}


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


def evaluate_send(
    sender_key: str,
    recipient_key: str,
    body: str,
    now: datetime,
    message_id: str,
    recipient_clocked_off: bool = False,
    teams_by_key: dict[str, Team] | None = None,
    names_by_key: dict[str, str] | None = None,
) -> dict[str, object]:
    """Evaluate an outgoing message against the recipient's clock-off state.

    When the recipient is clocked in, deliver immediately.
    When the recipient is clocked off, intercept and return an urgency prompt.
    """
    teams_map = teams_by_key or TEAMS_BY_KEY
    names_map = names_by_key or DEMO_NAMES

    if sender_key not in teams_map:
        raise ValueError(f"Unknown sender: {sender_key}")
    if recipient_key not in teams_map:
        raise ValueError(f"Unknown recipient: {recipient_key}")
    if sender_key == recipient_key:
        raise ValueError("Choose a different colleague as the recipient.")

    text = body.strip()
    if not text:
        raise ValueError("Enter a message before sending.")

    sender = teams_map[sender_key]
    recipient = teams_map[recipient_key]
    recipient_zone = ZoneInfo(recipient.zone)
    local_now = now.astimezone(recipient_zone)
    next_start = next_shift_start(recipient, now)
    next_window_label = format_local_moment(next_start, recipient)
    recipient_name = names_map[recipient_key]
    sender_name = names_map[sender_key]

    base = {
        "id": message_id,
        "sender_key": sender_key,
        "sender_name": sender_name,
        "sender_city": sender.city,
        "recipient_key": recipient_key,
        "recipient_name": recipient_name,
        "recipient_city": recipient.city,
        "body": text,
        "sent_local_label": format_local_moment(now, recipient),
        "recipient_local_clock": f"{local_now:%H:%M} {local_now.tzname()}",
        "next_window_label": next_window_label,
        "next_window_iso": next_start.isoformat(),
    }

    if not recipient_clocked_off:
        return {
            "action": "deliver_now",
            "message": {
                **base,
                "status": "delivered",
                "urgent": False,
                "off_work": False,
                "is_read": False,
                "inbox_deleted": False,
                "delivery_note": f"Delivered immediately to {recipient_name}.",
            },
        }

    prompt_text = (
        f"{recipient_name} is clocked off until {next_window_label}. "
        f"Your message will be held out of their inbox until they clock in. "
        f"Send as Standard (held until shift) or Mark as Urgent (deliver now)?"
    )
    return {
        "action": "ask_urgency",
        "pending": {
            **base,
            "prompt_text": prompt_text,
        },
    }


def resolve_pending_send(pending: dict[str, object], is_urgent: bool) -> dict[str, object]:
    """Finalize an intercepted message as Urgent (Break-Glass) or Standard (held)."""
    recipient_name = pending["recipient_name"]
    if is_urgent:
        return {
            **pending,
            "status": "delivered",
            "urgent": True,
            "off_work": True,
            "is_read": False,
            "inbox_deleted": False,
            "delivery_note": (
                f"URGENT (Break-Glass) — delivered immediately to {recipient_name} "
                f"while clocked off."
            ),
        }

    return {
        **pending,
        "status": "held",
        "urgent": False,
        "off_work": True,
        "is_read": False,
        "inbox_deleted": False,
        "delivery_note": (
            f"Held out of {recipient_name}'s inbox until they clock in "
            f"({pending['next_window_label']})."
        ),
    }
