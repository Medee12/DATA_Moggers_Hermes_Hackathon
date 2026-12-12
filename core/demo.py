"""A reproducible Wednesday. Times in snapshots are UTC, schedules are local."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Team:
    key: str
    city: str
    zone: str
    start_hour: int
    end_hour: int


TEAMS = (
    Team("cluj", "Cluj-Napoca", "Europe/Bucharest", 9, 17),
    Team("berlin", "Berlin", "Europe/Berlin", 9, 17),
    Team("new_york", "New York", "America/New_York", 9, 17),
)
HOME = TEAMS[0]
SCENARIOS = {
    "real": "Real time",
    "planning": "65 minutes before my shift ends",
    "after_five": "Five minutes after my shift",
    "morning": "My next workday starts",
    "overlap": "During the shared golden hour",
    "closing": "Five minutes before my shift ends",
    "overtime": "Twenty minutes after my shift",
}
# Demo dates are fixed. Shift-relative moments use the selected employee's
# local schedule; the overlap example is one shared instant for all employees.
_DEMO_DAY = datetime(2026, 12, 9).date()
_SHARED_OVERLAP = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)


def get_snapshot(key, team=HOME):
    if key == "real":
        return datetime.now(timezone.utc)
    if key in (None, "overlap") or key not in SCENARIOS:
        return _SHARED_OVERLAP
    zone = ZoneInfo(team.zone)
    shift_end = datetime.combine(_DEMO_DAY, time(team.end_hour), zone)
    if key == "morning":
        return datetime.combine(_DEMO_DAY + timedelta(days=1), time(team.start_hour), zone).astimezone(timezone.utc)
    offsets = {"planning": -65, "closing": -5, "after_five": 5, "overtime": 20}
    return (shift_end + timedelta(minutes=offsets[key])).astimezone(timezone.utc)


def local_shift(team, moment):
    zone = ZoneInfo(team.zone)
    day = moment.astimezone(zone).date()
    return (
        datetime.combine(day, time(team.start_hour), zone),
        datetime.combine(day, time(team.end_hour), zone),
    )


def shared_window(windows):
    """Return the common time interval, or None when the teams do not overlap."""
    start = max(start for start, _ in windows)
    end = min(end for _, end in windows)
    return (start, end) if start < end else None


def make_overview(now, home=HOME):
    """Project the team schedules onto the selected account's local day."""
    home_zone = ZoneInfo(home.zone)
    home_now = now.astimezone(home_zone)
    midnight = datetime.combine(home_now.date(), time.min, home_zone)
    next_midnight = midnight + timedelta(days=1)
    day_seconds = next_midnight.timestamp() - midnight.timestamp()

    def position(moment):
        percentage = (moment.timestamp() - midnight.timestamp()) / day_seconds * 100
        return round(min(100, max(0, percentage)), 3)

    windows = [local_shift(team, now) for team in TEAMS]
    overlap = shared_window(windows)
    in_overlap = bool(overlap and overlap[0] <= now < overlap[1])

    rows = []
    for team, (start, end) in zip(TEAMS, windows):
        local_now = now.astimezone(ZoneInfo(team.zone))
        rows.append({
            "city": team.city, "zone": local_now.tzname(),
            "clock": local_now.strftime("%H:%M"),
            "local_hours": f"{start:%H:%M}–{end:%H:%M}",
            "left": position(start), "width": position(end) - position(start),
            "on_shift": start <= now < end,
        })

    shift_start, shift_end = local_shift(home, now)
    minutes_to_start = int((shift_start - now).total_seconds() // 60)
    minutes_to_end = int((shift_end - now).total_seconds() // 60)
    return {
        "date": home_now.strftime("%A, %d %B %Y"),
        "home_clock": home_now.strftime("%H:%M"),
        "home_zone": home_now.tzname(),
        "minutes_to_end": minutes_to_end,
        "minutes_to_start": minutes_to_start,
        "in_overlap": in_overlap,
        "overlap_label": (f"{overlap[0].astimezone(home_zone):%H:%M}–"
                          f"{overlap[1].astimezone(home_zone):%H:%M}"
                          if overlap else "No overlap"),
        "shared_left": position(overlap[0]) if overlap else 0,
        "shared_width": position(overlap[1]) - position(overlap[0]) if overlap else 0,
        "now_left": position(now),
        "rows": rows,
    }
