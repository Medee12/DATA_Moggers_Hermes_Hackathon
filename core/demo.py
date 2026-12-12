"""A reproducible Wednesday. Times in snapshots are UTC, schedules are local."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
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
    Team("cluj_radu", "Cluj-Napoca", "Europe/Bucharest", 9, 17),
    Team("dublin", "Dublin", "Europe/Dublin", 9, 17),
    Team("amsterdam", "Amsterdam", "Europe/Amsterdam", 9, 17),
    Team("sao_paulo", "São Paulo", "America/Sao_Paulo", 9, 17),
    Team("toronto", "Toronto", "America/Toronto", 9, 17),
)
DEMO_NAMES = {
    "cluj": "Ana",
    "berlin": "Luca",
    "new_york": "Sam",
    "cluj_radu": "Radu",
    "dublin": "Nora",
    "amsterdam": "Daan",
    "sao_paulo": "Mateo",
    "toronto": "Priya",
}
DEMO_ROLES = {
    "cluj": "Backend Engineer",
    "berlin": "DevOps Engineer",
    "new_york": "Site Reliability Engineer",
    "cluj_radu": "Frontend Engineer",
    "dublin": "Cloud Platform Engineer",
    "amsterdam": "Product Designer",
    "sao_paulo": "Data & ML Engineer",
    "toronto": "Security Engineer",
}
COUNTRY_BY_TEAM = {
    "cluj": "RO",
    "cluj_radu": "RO",
    "berlin": "DE",
    "new_york": "US",
    "dublin": "IE",
    "amsterdam": "NL",
    "sao_paulo": "BR",
    "toronto": "CA",
}
COUNTRY_BY_ZONE = {
    "Europe/Bucharest": "RO",
    "Europe/Berlin": "DE",
    "America/New_York": "US",
    "Europe/Dublin": "IE",
    "Europe/Amsterdam": "NL",
    "America/Sao_Paulo": "BR",
    "America/Toronto": "CA",
}
# Real 2026 national public holidays by ISO country code and local date.
PUBLIC_HOLIDAYS: dict[tuple[str, date], str] = {
    ("RO", date(2026, 11, 30)): "St. Andrew's Day (Romania)",
    ("RO", date(2026, 12, 1)): "Great Union Day (Romania)",
    ("DE", date(2026, 10, 3)): "German Unity Day (Germany)",
    ("US", date(2026, 11, 26)): "Thanksgiving Day (United States)",
    ("IE", date(2026, 3, 17)): "St. Patrick's Day (Ireland)",
    ("NL", date(2026, 4, 27)): "King's Day (Netherlands)",
    ("BR", date(2026, 9, 7)): "Independence Day (Brazil)",
    ("CA", date(2026, 7, 1)): "Canada Day (Canada)",
}
HOME = TEAMS[0]
DEFAULT_DEMO_DATE = date(2026, 12, 9)
DEMO_DATE_PRESETS: tuple[dict[str, str], ...] = (
    {"date": "2026-12-09", "label": "Wed 9 Dec · Normal workday"},
    {"date": "2026-12-01", "label": "Tue 1 Dec · Romania Holiday"},
    {"date": "2026-11-26", "label": "Thu 26 Nov · US Thanksgiving"},
    {"date": "2026-12-12", "label": "Sat 12 Dec · Weekend"},
)
SCENARIOS = {
    "real": "Real time",
    "planning": "65 minutes before my shift ends",
    "after_five": "Five minutes after my shift",
    "morning": "My next workday starts",
    "overlap": "During the shared golden hour",
    "closing": "Five minutes before my shift ends",
    "overtime": "Twenty minutes after my shift",
    "holiday_ro": "Romania national holiday · Great Union Day (1 Dec)",
}
# Demo dates are fixed unless the user picks another calendar date. Shift-relative
# moments use the selected employee's local schedule; overlap uses 14:30 UTC on the chosen date.
_DEMO_DAY = DEFAULT_DEMO_DATE
_SHARED_OVERLAP = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
_HOLIDAY_RO_MOMENT = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)


def parse_demo_date(value: date | str | None) -> date:
    """Parse an ISO YYYY-MM-DD date string or date object, defaulting to 2026-12-09."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    return DEFAULT_DEMO_DATE


def country_for_team(team: Team) -> str | None:
    return COUNTRY_BY_TEAM.get(team.key) or COUNTRY_BY_ZONE.get(team.zone)


def holidays_by_iso_date() -> dict[str, list[dict[str, str]]]:
    """Return a JSON-ready mapping of 'YYYY-MM-DD' -> list of {country, name}."""
    grouped: dict[str, list[dict[str, str]]] = {}
    for (country, day), name in sorted(PUBLIC_HOLIDAYS.items(), key=lambda item: (item[0][1], item[0][0])):
        grouped.setdefault(day.isoformat(), []).append({"country": country, "name": name})
    return grouped


def holiday_for(team: Team, moment: datetime) -> str | None:
    """Return the public holiday name if `moment` falls on a national holiday for `team`."""
    country = country_for_team(team)
    if not country:
        return None
    local_day = moment.astimezone(ZoneInfo(team.zone)).date()
    return PUBLIC_HOLIDAYS.get((country, local_day))


def weekend_for(team: Team, moment: datetime) -> str | None:
    """Return 'Weekend (Saturday)' / 'Weekend (Sunday)' if `moment` is on a local weekend."""
    local_day = moment.astimezone(ZoneInfo(team.zone)).date()
    if local_day.weekday() == 5:
        return "Weekend (Saturday)"
    if local_day.weekday() == 6:
        return "Weekend (Sunday)"
    return None


def non_working_reason(team: Team, moment: datetime) -> str | None:
    """Return the national holiday or weekend reason if `team` is not scheduled on `moment`'s local date."""
    return holiday_for(team, moment) or weekend_for(team, moment)


def next_working_shift_start(team: Team, moment: datetime) -> datetime:
    """Return the next local shift start for `team`, skipping weekends and national holidays."""
    zone = ZoneInfo(team.zone)
    local_now = moment.astimezone(zone)
    candidate_day = local_now.date()
    today_start = datetime.combine(candidate_day, time(team.start_hour), zone)
    if local_now >= today_start or non_working_reason(team, today_start):
        candidate_day += timedelta(days=1)
    for _ in range(14):
        candidate_start = datetime.combine(candidate_day, time(team.start_hour), zone)
        if not non_working_reason(team, candidate_start):
            return candidate_start
        candidate_day += timedelta(days=1)
    return datetime.combine(candidate_day, time(team.start_hour), zone)


def get_snapshot(key, team=HOME, demo_date: date | str | None = None):
    if key == "real":
        return datetime.now(timezone.utc)
    if key == "holiday_ro" and demo_date is None:
        return _HOLIDAY_RO_MOMENT
    base_day = parse_demo_date(demo_date)
    if key in (None, "overlap", "holiday_ro") or key not in SCENARIOS:
        return datetime(base_day.year, base_day.month, base_day.day, 14, 30, tzinfo=timezone.utc)
    zone = ZoneInfo(team.zone)
    shift_end = datetime.combine(base_day, time(team.end_hour), zone)
    if key == "morning":
        return next_working_shift_start(team, shift_end).astimezone(timezone.utc)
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
    off_reasons_by_key = {team.key: non_working_reason(team, now) for team in TEAMS}
    holidays_by_key = {team.key: holiday_for(team, now) for team in TEAMS}
    any_off_day = any(off_reasons_by_key.values())
    overlap = None if any_off_day else shared_window(windows)
    in_overlap = bool(overlap and overlap[0] <= now < overlap[1])

    rows = []
    for team, (start, end) in zip(TEAMS, windows):
        local_now = now.astimezone(ZoneInfo(team.zone))
        off_reason = off_reasons_by_key[team.key]
        rows.append({
            "key": team.key,
            "name": DEMO_NAMES.get(team.key, team.city),
            "role": DEMO_ROLES.get(team.key, ""),
            "city": team.city, "zone": local_now.tzname(),
            "clock": local_now.strftime("%H:%M"),
            "local_hours": off_reason if off_reason else f"{start:%H:%M}–{end:%H:%M}",
            "left": 0 if off_reason else position(start),
            "width": 0 if off_reason else position(end) - position(start),
            "on_shift": False if off_reason else (start <= now < end),
            "holiday": holidays_by_key[team.key],
            "off_reason": off_reason,
        })

    off_teammates = [r for r in rows if r["off_reason"]]
    all_weekend = bool(rows) and all(r["off_reason"] and not r["holiday"] for r in rows)
    home_off_reason = off_reasons_by_key.get(home.key)
    home_holiday = holidays_by_key.get(home.key)
    next_work_start = next_working_shift_start(home, now) if home_off_reason else None
    shift_start, shift_end = local_shift(home, now)
    minutes_to_start = int((shift_start - now).total_seconds() // 60)
    minutes_to_end = int((shift_end - now).total_seconds() // 60)
    return {
        "date": home_now.strftime("%A, %d %B %Y"),
        "date_iso": home_now.date().isoformat(),
        "home_clock": home_now.strftime("%H:%M"),
        "home_zone": home_now.tzname(),
        "home_holiday": home_holiday,
        "home_off_reason": home_off_reason,
        "home_next_work": f"{next_work_start:%a %d %b at %H:%M %Z}" if next_work_start else None,
        "all_weekend": all_weekend,
        "holiday_names": sorted({r["off_reason"] for r in off_teammates}),
        "holiday_people": [r["name"] for r in off_teammates],
        "minutes_to_end": minutes_to_end,
        "minutes_to_start": minutes_to_start,
        "in_overlap": in_overlap,
        "overlap_label": (f"{overlap[0].astimezone(home_zone):%H:%M}–"
                          f"{overlap[1].astimezone(home_zone):%H:%M}"
                          if overlap else ("Weekend · Off duty" if all_weekend else "No full-team overlap")),
        "shared_left": position(overlap[0]) if overlap else 0,
        "shared_width": position(overlap[1]) - position(overlap[0]) if overlap else 0,
        "now_left": position(now),
        "rows": rows,
    }
