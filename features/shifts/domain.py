"""Domain rules for Person 2 · Shifts (work-tab activity, wrap-up reminder, clock-out)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from core.demo import HOME, Team, get_snapshot, local_shift

DEMO_DATE = datetime(2026, 12, 9, tzinfo=timezone.utc).date()
CLUJ_ZONE = ZoneInfo(HOME.zone)

# Guided demo instants matching docs/PROJECT_PLAN.md (UTC equivalents of Cluj local times).
GUIDED_SNAPSHOTS: dict[str, datetime] = {
    "planning": datetime(2026, 12, 9, 13, 55, tzinfo=timezone.utc),   # 15:55 Cluj
    "after_five": datetime(2026, 12, 9, 15, 5, tzinfo=timezone.utc),  # 17:05 Cluj
    "morning": datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc),     # Thu 09:00 Cluj
}

DEFAULT_INTERVAL_ID = "after_shift_1700_1705"
SIMULATED_AFTER_SHIFT_MINUTES = 5
REMINDER_THRESHOLD_MINUTES = 5

# Session keys agreed in docs/PROJECT_PLAN.md (plus shift-owned internal flags).
SESSION_ACTIVE_MINUTES = "shift_active_minutes"
SESSION_OVERTIME_MINUTES = "shift_overtime_minutes"
SESSION_CLOCKED_OUT = "shift_clocked_out"
SESSION_CLOCK_OUT_AT = "shift_clock_out_at"
SESSION_REMINDER_FIRED = "shift_reminder_fired"
SESSION_REMINDER_PENDING = "shift_reminder_pending"
SESSION_RECORDED_INTERVALS = "shift_recorded_intervals"
SESSION_ACTIVITY_SOURCE = "shift_activity_source"
SESSION_ACTIVITY_TAB = "shift_activity_tab"
SESSION_DEMO_PHASE = "demo_phase"


@dataclass(frozen=True)
class WorkTabInterval:
    """Represents a fictional or reported work-tab interval after shift end."""

    interval_id: str
    start: datetime
    end: datetime
    minutes: int
    source: str = "simulated"
    tab_title: str = "Work tab (Simulated)"


def resolve_shift_moment(scenario: str | None, demo_phase: str | None = None) -> datetime:
    """Return the active timezone-aware instant for Shifts.

    Uses `demo_phase` when set (from the guided flow), otherwise falls back to
    `core.demo.get_snapshot(scenario)`. Supports `planning`, `after_five`, and
    `morning` even before `core/demo.py` defines them.
    """
    key = demo_phase or scenario or "overlap"
    if key in GUIDED_SNAPSHOTS:
        # Prefer core.demo if it already defines this guided key, otherwise use local table.
        candidate = get_snapshot(key)
        if candidate != get_snapshot("overlap"):
            return candidate
        return GUIDED_SNAPSHOTS[key]
    return get_snapshot(key)


def build_after_shift_interval(
    team: Team,
    moment: datetime,
    minutes: int = SIMULATED_AFTER_SHIFT_MINUTES,
    interval_id: str = DEFAULT_INTERVAL_ID,
    source: str = "simulated",
    tab_title: str = "Work tab (Simulated)",
) -> WorkTabInterval:
    """Construct the 17:00–17:05 (or custom-duration) post-shift work-tab interval."""
    _, shift_end = local_shift(team, moment)
    safe_minutes = max(0, int(minutes))
    return WorkTabInterval(
        interval_id=interval_id,
        start=shift_end,
        end=shift_end + timedelta(minutes=safe_minutes),
        minutes=safe_minutes,
        source=source,
        tab_title=tab_title,
    )


def compute_overtime_minutes(
    shift_end: datetime,
    clock_out_at: datetime | None,
    clocked_out: bool,
) -> int:
    """Compute recorded overtime minutes from clock-out relative to scheduled shift end.

    Before clock-out, recorded overtime is always 0.
    """
    if not clocked_out or clock_out_at is None:
        return 0
    delta_seconds = (clock_out_at - shift_end).total_seconds()
    return max(0, int(delta_seconds // 60))


def should_trigger_reminder(
    active_minutes: int,
    clocked_out: bool,
    already_fired: bool,
    threshold: int = REMINDER_THRESHOLD_MINUTES,
) -> bool:
    """Return True only when the private wrap-up reminder should fire once."""
    if clocked_out or already_fired:
        return False
    return active_minutes >= threshold


def format_reminder_message(team: Team, active_minutes: int, shift_end: datetime) -> str:
    """Build the private in-app wrap-up reminder message."""
    return (
        f"Private reminder for {team.city}: you have {active_minutes} min of work-tab "
        f"activity past your {shift_end:%H:%M} clock-out. Wrap up and clock out when ready."
    )


def apply_activity_to_state(
    state: dict,
    team: Team,
    minutes: int = SIMULATED_AFTER_SHIFT_MINUTES,
    interval_id: str = DEFAULT_INTERVAL_ID,
    source: str = "simulated",
    tab_title: str = "Work tab (Simulated)",
    moment: datetime | None = None,
) -> dict:
    """Record work-tab activity idempotently in a mutable session-like dict.

    Repeating the same `interval_id` (or calling after clock-out) will not
    double-count minutes or replay the one-time reminder.
    """
    now = moment or GUIDED_SNAPSHOTS["after_five"]
    interval = build_after_shift_interval(
        team=team,
        moment=now,
        minutes=minutes,
        interval_id=interval_id,
        source=source,
        tab_title=tab_title,
    )

    clocked_out = bool(state.get(SESSION_CLOCKED_OUT, False))
    active_minutes = int(state.get(SESSION_ACTIVE_MINUTES, 0) or 0)
    recorded_ids = list(state.get(SESSION_RECORDED_INTERVALS, []))
    already_fired = bool(state.get(SESSION_REMINDER_FIRED, False))

    added_minutes = 0
    if not clocked_out and interval.interval_id not in recorded_ids and interval.minutes > 0:
        recorded_ids.append(interval.interval_id)
        active_minutes += interval.minutes
        added_minutes = interval.minutes
        state[SESSION_RECORDED_INTERVALS] = recorded_ids
        state[SESSION_ACTIVE_MINUTES] = active_minutes
        state[SESSION_ACTIVITY_SOURCE] = interval.source
        state[SESSION_ACTIVITY_TAB] = interval.tab_title
        state[SESSION_DEMO_PHASE] = "after_five"
    else:
        state.setdefault(SESSION_ACTIVE_MINUTES, active_minutes)

    # Before clock-out, recorded overtime stays 0.
    if not clocked_out:
        state[SESSION_OVERTIME_MINUTES] = 0

    trigger_now = should_trigger_reminder(
        active_minutes=active_minutes,
        clocked_out=clocked_out,
        already_fired=already_fired,
    )
    if trigger_now:
        state[SESSION_REMINDER_FIRED] = True
        state[SESSION_REMINDER_PENDING] = True

    _, shift_end = local_shift(team, now)
    return {
        "interval": interval,
        "added_minutes": added_minutes,
        "active_minutes": int(state.get(SESSION_ACTIVE_MINUTES, 0) or 0),
        "overtime_minutes": int(state.get(SESSION_OVERTIME_MINUTES, 0) or 0),
        "clocked_out": clocked_out,
        "reminder_triggered": trigger_now,
        "reminder_fired": bool(state.get(SESSION_REMINDER_FIRED, False)),
        "reminder_message": (
            format_reminder_message(team, active_minutes, shift_end)
            if (trigger_now or state.get(SESSION_REMINDER_FIRED))
            else ""
        ),
    }


def apply_clock_out_to_state(
    state: dict,
    team: Team,
    clock_out_at: datetime,
) -> int:
    """Clock the user out idempotently and record overtime relative to shift end."""
    if state.get(SESSION_CLOCKED_OUT):
        return int(state.get(SESSION_OVERTIME_MINUTES, 0) or 0)

    _, shift_end = local_shift(team, clock_out_at)
    overtime = compute_overtime_minutes(
        shift_end=shift_end,
        clock_out_at=clock_out_at,
        clocked_out=True,
    )
    state[SESSION_CLOCKED_OUT] = True
    state[SESSION_CLOCK_OUT_AT] = clock_out_at.isoformat()
    state[SESSION_OVERTIME_MINUTES] = overtime
    state[SESSION_REMINDER_PENDING] = False
    return overtime


def build_shift_view(state: dict, team: Team, now: datetime, consume_reminder: bool = True) -> dict:
    """Build template/API view data from current session state and demo instant."""
    start, end = local_shift(team, now)
    remaining = int((end - now).total_seconds() // 60)

    clocked_out = bool(state.get(SESSION_CLOCKED_OUT, False))
    active_minutes = int(state.get(SESSION_ACTIVE_MINUTES, 0) or 0)
    recorded_overtime = int(state.get(SESSION_OVERTIME_MINUTES, 0) or 0) if clocked_out else 0

    if consume_reminder:
        reminder_now = bool(state.pop(SESSION_REMINDER_PENDING, False))
    else:
        reminder_now = bool(state.get(SESSION_REMINDER_PENDING, False))

    reminder_fired = bool(state.get(SESSION_REMINDER_FIRED, False))
    reminder_message = (
        format_reminder_message(team, active_minutes, end) if reminder_now else ""
    )

    clock_out_iso = state.get(SESSION_CLOCK_OUT_AT)
    clock_out_label = ""
    if clocked_out and isinstance(clock_out_iso, str) and clock_out_iso:
        try:
            clock_out_dt = datetime.fromisoformat(clock_out_iso).astimezone(ZoneInfo(team.zone))
            clock_out_label = clock_out_dt.strftime("%H:%M")
        except ValueError:
            clock_out_label = ""

    interval = build_after_shift_interval(
        team=team,
        moment=now,
        minutes=active_minutes or SIMULATED_AFTER_SHIFT_MINUTES,
        source=str(state.get(SESSION_ACTIVITY_SOURCE, "simulated")),
        tab_title=str(state.get(SESSION_ACTIVITY_TAB, "Work tab (Simulated)")),
    )

    return {
        "start": start,
        "end": end,
        "now": now.astimezone(ZoneInfo(team.zone)),
        "remaining": remaining,
        "clocked_in": not clocked_out,
        "clocked_out": clocked_out,
        "clock_out_label": clock_out_label,
        "active_minutes": active_minutes,
        "recorded_overtime_minutes": recorded_overtime,
        "reminder_now": reminder_now,
        "reminder_fired": reminder_fired,
        "reminder_message": reminder_message,
        "activity_source": str(state.get(SESSION_ACTIVITY_SOURCE, "simulated")),
        "activity_tab": str(state.get(SESSION_ACTIVITY_TAB, "Work tab (Simulated)")),
        "interval_label": f"{interval.start:%H:%M}–{interval.end:%H:%M}",
        "demo_phase": state.get(SESSION_DEMO_PHASE),
    }
