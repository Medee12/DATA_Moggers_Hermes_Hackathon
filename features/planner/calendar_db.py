"""Mock SQLite calendar database and .ics / .json upload parsers for Planner.

Uses only Python's standard library (sqlite3, json, zoneinfo) so no external
calendar API permissions or extra pip dependencies are required.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_PLANNER_DIR = Path(__file__).resolve().parent
SEED_FILE = _PLANNER_DIR / "seed_calendars.json"
SAMPLE_DIR = _PLANNER_DIR / "sample_calendars"
SEED_SCHEMA_VERSION = 2

COMMON_TIMEZONES: tuple[tuple[str, str], ...] = (
    ("Europe/Bucharest", "Cluj-Napoca / Bucharest (EET)"),
    ("Europe/Berlin", "Berlin (CET)"),
    ("Europe/Amsterdam", "Amsterdam (CET)"),
    ("Europe/Dublin", "Dublin (GMT)"),
    ("Europe/London", "London (GMT)"),
    ("Europe/Madrid", "Madrid (CET)"),
    ("Europe/Paris", "Paris (CET)"),
    ("America/Sao_Paulo", "São Paulo (BRT)"),
    ("America/New_York", "New York (EST)"),
    ("America/Toronto", "Toronto (EST)"),
    ("America/Chicago", "Chicago (CST)"),
    ("America/Los_Angeles", "Los Angeles (PST)"),
    ("Asia/Tokyo", "Tokyo (JST)"),
    ("UTC", "UTC"),
)

SAMPLE_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": "maya_london",
        "filename": "maya_london.ics",
        "label": "Maya · London (.ics, blocks 16:00 Cluj)",
        "name": "Maya",
        "city": "London",
        "timezone": "Europe/London",
    },
    {
        "id": "elena_madrid",
        "filename": "elena_madrid.json",
        "label": "Elena · Madrid (.json, splits hour into 15-min slots)",
        "name": "Elena",
        "city": "Madrid",
        "timezone": "Europe/Madrid",
    },
    {
        "id": "pierre_paris_holiday",
        "filename": "pierre_paris_holiday.ics",
        "label": "Pierre · Paris (.ics, National Holiday all-day)",
        "name": "Pierre",
        "city": "Paris",
        "timezone": "Europe/Paris",
    },
)

_CITY_TIMEZONE_HINTS = {
    "cluj": "Europe/Bucharest",
    "bucharest": "Europe/Bucharest",
    "berlin": "Europe/Berlin",
    "amsterdam": "Europe/Amsterdam",
    "dublin": "Europe/Dublin",
    "london": "Europe/London",
    "madrid": "Europe/Madrid",
    "paris": "Europe/Paris",
    "sao_paulo": "America/Sao_Paulo",
    "new_york": "America/New_York",
    "toronto": "America/Toronto",
    "ny": "America/New_York",
    "tokyo": "Asia/Tokyo",
}


@dataclass(frozen=True)
class CalendarEvent:
    """One scheduled busy block, meeting, focus block, or holiday in UTC."""

    id: int
    calendar_id: int
    title: str
    start_utc: datetime
    end_utc: datetime
    kind: str = "meeting"
    enabled: bool = True
    description: str = ""
    created_by: str = ""
    meeting_group_id: str = ""


@dataclass(frozen=True)
class CalendarProfile:
    """One employee's calendar stored in the local mock SQLite database."""

    id: int
    person_key: str
    name: str
    city: str
    timezone: str
    shift_start_hour: int
    shift_end_hour: int
    is_default: bool
    source: str
    events: tuple[CalendarEvent, ...] = ()


@dataclass(frozen=True)
class ParsedEvent:
    """Intermediate event parsed from .ics or .json before saving to SQLite."""

    title: str
    start_utc: datetime
    end_utc: datetime
    kind: str = "meeting"
    enabled: bool = True
    description: str = ""


@dataclass(frozen=True)
class ParsedCalendarPayload:
    """Metadata + events extracted from an uploaded .ics or .json file."""

    person_key: str | None
    name: str | None
    city: str | None
    timezone: str | None
    shift_start_hour: int | None
    shift_end_hour: int | None
    events: tuple[ParsedEvent, ...]


def get_default_db_path() -> Path:
    configured = os.environ.get("PLANNER_DB_PATH")
    if configured:
        return Path(configured)
    return Path(tempfile.gettempdir()) / "golden_hour_planner.db"


@contextmanager
def _connect(db_path: str | Path | None = None):
    target = Path(db_path) if db_path is not None else get_default_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _validate_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA time zone: {tz_name!r}") from exc


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    return slug or "calendar"


def _infer_kind(title: str, categories: str = "") -> str:
    combined = f"{title} {categories}".lower()
    if "holiday" in combined or "day off" in combined or "ooo" in combined:
        return "holiday"
    if "focus" in combined or "deep work" in combined:
        return "focus"
    return "meeting"


def _parse_iso_datetime(value: str, default_zone: ZoneInfo) -> datetime:
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    if len(cleaned) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        parsed_day = date.fromisoformat(cleaned)
        return datetime.combine(parsed_day, time.min, default_zone).astimezone(timezone.utc)
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None or dt.utcoffset() is None:
        dt = dt.replace(tzinfo=default_zone)
    return dt.astimezone(timezone.utc)


def _seed_into_connection(
    conn: sqlite3.Connection,
    *,
    only_missing: bool = False,
    backfill_events: bool = False,
) -> None:
    entries = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    now_iso = datetime.now(timezone.utc).isoformat()
    existing_map = {
        str(row["person_key"]): int(row["id"])
        for row in conn.execute("SELECT id, person_key FROM calendars").fetchall()
    } if (only_missing or backfill_events) else {}
    for entry in entries:
        zone = _validate_timezone(entry["timezone"])
        if entry["person_key"] in existing_map:
            if not backfill_events:
                continue
            cal_id = existing_map[entry["person_key"]]
        else:
            cur = conn.execute(
                """
                INSERT INTO calendars (
                    person_key, name, city, timezone,
                    shift_start_hour, shift_end_hour, is_default, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["person_key"],
                    entry["name"],
                    entry["city"],
                    entry["timezone"],
                    int(entry.get("shift_start_hour", 9)),
                    int(entry.get("shift_end_hour", 17)),
                    1 if entry.get("is_default", True) else 0,
                    "seed",
                    now_iso,
                ),
            )
            cal_id = int(cur.lastrowid)
        for ev in entry.get("events", []):
            start_utc = _parse_iso_datetime(ev["start"], zone)
            end_utc = _parse_iso_datetime(ev["end"], zone)
            if backfill_events:
                exists = conn.execute(
                    """
                    SELECT 1 FROM calendar_events
                    WHERE calendar_id = ? AND title = ? AND start_utc = ? AND end_utc = ?
                    """,
                    (cal_id, ev["title"], start_utc.isoformat(), end_utc.isoformat()),
                ).fetchone()
                if exists:
                    continue
            conn.execute(
                """
                INSERT INTO calendar_events (
                    calendar_id, title, start_utc, end_utc, kind, enabled,
                    description, created_by, meeting_group_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '')
                """,
                (
                    cal_id,
                    ev["title"],
                    start_utc.isoformat(),
                    end_utc.isoformat(),
                    ev.get("kind", "meeting"),
                    1 if ev.get("enabled", True) else 0,
                    str(ev.get("description", "")).strip(),
                ),
            )


def init_db(db_path: str | Path | None = None) -> None:
    """Create the mock calendar SQLite schema and ensure default calendars are seeded."""
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS calendars (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_key TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                city TEXT NOT NULL,
                timezone TEXT NOT NULL,
                shift_start_hour INTEGER NOT NULL DEFAULT 9,
                shift_end_hour INTEGER NOT NULL DEFAULT 17,
                is_default INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'seed',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS calendar_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                calendar_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                start_utc TEXT NOT NULL,
                end_utc TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'meeting',
                enabled INTEGER NOT NULL DEFAULT 1,
                description TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                meeting_group_id TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (calendar_id) REFERENCES calendars (id) ON DELETE CASCADE
            );
            """
        )
        existing_cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(calendar_events)").fetchall()
        }
        if "description" not in existing_cols:
            conn.execute(
                "ALTER TABLE calendar_events ADD COLUMN description TEXT NOT NULL DEFAULT ''"
            )
        if "created_by" not in existing_cols:
            conn.execute(
                "ALTER TABLE calendar_events ADD COLUMN created_by TEXT NOT NULL DEFAULT ''"
            )
        if "meeting_group_id" not in existing_cols:
            conn.execute(
                "ALTER TABLE calendar_events ADD COLUMN meeting_group_id TEXT NOT NULL DEFAULT ''"
            )
        count = conn.execute("SELECT COUNT(*) FROM calendars").fetchone()[0]
        schema_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if count == 0:
            _seed_into_connection(conn)
            conn.execute(f"PRAGMA user_version = {SEED_SCHEMA_VERSION}")
        elif schema_ver < SEED_SCHEMA_VERSION:
            _seed_into_connection(conn, only_missing=True, backfill_events=True)
            conn.execute(f"PRAGMA user_version = {SEED_SCHEMA_VERSION}")
        else:
            _seed_into_connection(conn, only_missing=True)


def reset_db(db_path: str | Path | None = None) -> None:
    """Restore the mock calendar database to the default 8-person team seed."""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM calendar_events")
        conn.execute("DELETE FROM calendars")
        _seed_into_connection(conn)


def _row_to_event(row: sqlite3.Row) -> CalendarEvent:
    keys = set(row.keys())
    return CalendarEvent(
        id=int(row["id"]),
        calendar_id=int(row["calendar_id"]),
        title=str(row["title"]),
        start_utc=datetime.fromisoformat(row["start_utc"]).astimezone(timezone.utc),
        end_utc=datetime.fromisoformat(row["end_utc"]).astimezone(timezone.utc),
        kind=str(row["kind"]),
        enabled=bool(row["enabled"]),
        description=str(row["description"]) if "description" in keys else "",
        created_by=str(row["created_by"]) if "created_by" in keys else "",
        meeting_group_id=str(row["meeting_group_id"]) if "meeting_group_id" in keys else "",
    )


def list_calendars(db_path: str | Path | None = None) -> tuple[CalendarProfile, ...]:
    """Return all employee calendars and their events from the SQLite mock DB."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cal_rows = conn.execute(
            "SELECT * FROM calendars ORDER BY is_default DESC, id ASC"
        ).fetchall()
        ev_rows = conn.execute(
            "SELECT * FROM calendar_events ORDER BY start_utc ASC, id ASC"
        ).fetchall()

    events_by_cal: dict[int, list[CalendarEvent]] = {}
    for row in ev_rows:
        event = _row_to_event(row)
        events_by_cal.setdefault(event.calendar_id, []).append(event)

    profiles: list[CalendarProfile] = []
    for row in cal_rows:
        cal_id = int(row["id"])
        profiles.append(
            CalendarProfile(
                id=cal_id,
                person_key=str(row["person_key"]),
                name=str(row["name"]),
                city=str(row["city"]),
                timezone=str(row["timezone"]),
                shift_start_hour=int(row["shift_start_hour"]),
                shift_end_hour=int(row["shift_end_hour"]),
                is_default=bool(row["is_default"]),
                source=str(row["source"]),
                events=tuple(events_by_cal.get(cal_id, ())),
            )
        )
    return tuple(profiles)


def get_calendar(person_key: str, db_path: str | Path | None = None) -> CalendarProfile | None:
    for profile in list_calendars(db_path):
        if profile.person_key == person_key:
            return profile
    return None


def upsert_calendar(
    *,
    person_key: str | None = None,
    name: str,
    city: str,
    timezone_name: str,
    shift_start_hour: int = 9,
    shift_end_hour: int = 17,
    source: str = "upload",
    events: tuple[ParsedEvent, ...] = (),
    replace_events: bool = False,
    db_path: str | Path | None = None,
) -> tuple[CalendarProfile, int]:
    """Create or update a calendar in SQLite and insert its parsed events."""
    init_db(db_path)
    _validate_timezone(timezone_name)
    if not (0 <= shift_start_hour < shift_end_hour <= 24):
        raise ValueError("Shift start hour must be earlier than shift end hour (0-24).")
    clean_name = name.strip() or "Teammate"
    clean_city = city.strip() or clean_name
    now_iso = datetime.now(timezone.utc).isoformat()

    with _connect(db_path) as conn:
        existing = None
        if person_key:
            existing = conn.execute(
                "SELECT * FROM calendars WHERE person_key = ?", (person_key,)
            ).fetchone()

        if existing is not None:
            cal_id = int(existing["id"])
            final_key = str(existing["person_key"])
            if replace_events:
                conn.execute("DELETE FROM calendar_events WHERE calendar_id = ?", (cal_id,))
        else:
            base_key = _slugify(person_key or f"{clean_name}_{clean_city}")
            final_key = base_key
            suffix = 2
            while conn.execute(
                "SELECT 1 FROM calendars WHERE person_key = ?", (final_key,)
            ).fetchone():
                final_key = f"{base_key}_{suffix}"
                suffix += 1
            cur = conn.execute(
                """
                INSERT INTO calendars (
                    person_key, name, city, timezone,
                    shift_start_hour, shift_end_hour, is_default, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    final_key,
                    clean_name,
                    clean_city,
                    timezone_name,
                    int(shift_start_hour),
                    int(shift_end_hour),
                    source,
                    now_iso,
                ),
            )
            cal_id = int(cur.lastrowid)

        inserted = 0
        for ev in events:
            if ev.end_utc <= ev.start_utc:
                continue
            duplicate = conn.execute(
                """
                SELECT 1 FROM calendar_events
                WHERE calendar_id = ? AND title = ? AND start_utc = ? AND end_utc = ?
                """,
                (cal_id, ev.title, ev.start_utc.isoformat(), ev.end_utc.isoformat()),
            ).fetchone()
            if duplicate:
                continue
            conn.execute(
                """
                INSERT INTO calendar_events (
                    calendar_id, title, start_utc, end_utc, kind, enabled,
                    description, created_by, meeting_group_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '')
                """,
                (
                    cal_id,
                    ev.title,
                    ev.start_utc.isoformat(),
                    ev.end_utc.isoformat(),
                    ev.kind,
                    1 if ev.enabled else 0,
                    ev.description,
                ),
            )
            inserted += 1

    profile = get_calendar(final_key, db_path)
    assert profile is not None
    return profile, inserted


def _find_overlap_in_profile(
    profile: CalendarProfile,
    start_utc: datetime,
    end_utc: datetime,
) -> CalendarEvent | None:
    """Return the first enabled event on `profile` overlapping [start_utc, end_utc)."""
    for ev in profile.events:
        if ev.enabled and ev.start_utc < end_utc and ev.end_utc > start_utc:
            return ev
    return None


def add_event_to_calendar(
    person_key: str,
    *,
    title: str,
    start_local: str,
    end_local: str,
    kind: str = "meeting",
    description: str = "",
    created_by: str = "",
    db_path: str | Path | None = None,
) -> CalendarEvent:
    """Add one busy event or holiday to an existing calendar using its local time zone."""
    profile = get_calendar(person_key, db_path)
    if profile is None:
        raise ValueError(f"Calendar not found: {person_key!r}")
    zone = _validate_timezone(profile.timezone)
    start_utc = _parse_iso_datetime(start_local, zone)
    end_utc = _parse_iso_datetime(end_local, zone)
    if end_utc <= start_utc:
        raise ValueError("Event end time must be after start time.")
    if kind == "meeting":
        conflict = _find_overlap_in_profile(profile, start_utc, end_utc)
        if conflict is not None:
            raise ValueError(
                f"Cannot double-book {profile.name}: overlaps with '{conflict.title}'."
            )
    clean_title = title.strip() or "Busy"
    clean_description = description.strip()
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO calendar_events (
                calendar_id, title, start_utc, end_utc, kind, enabled,
                description, created_by, meeting_group_id
            )
            VALUES (?, ?, ?, ?, ?, 1, ?, ?, '')
            """,
            (
                profile.id,
                clean_title,
                start_utc.isoformat(),
                end_utc.isoformat(),
                kind,
                clean_description,
                created_by.strip(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM calendar_events WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return _row_to_event(row)


def schedule_meeting(
    person_keys: list[str] | tuple[str, ...],
    *,
    title: str,
    description: str = "",
    start_utc: datetime,
    end_utc: datetime,
    created_by: str,
    blocked_intervals_by_person: dict[str, tuple[tuple[datetime, datetime], str]] | None = None,
    db_path: str | Path | None = None,
) -> tuple[str, list[CalendarProfile]]:
    """Atomically book a meeting onto all selected calendars if every calendar is free."""
    init_db(db_path)
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Please enter a meeting title so participants know what it is about.")
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("Meeting start and end times must be timezone-aware.")
    utc_start = start_utc.astimezone(timezone.utc)
    utc_end = end_utc.astimezone(timezone.utc)
    if utc_end <= utc_start:
        raise ValueError("Meeting end time must be after start time.")

    unique_keys: list[str] = []
    for key in person_keys:
        if key not in unique_keys:
            unique_keys.append(key)
    if not unique_keys:
        raise ValueError("Select at least one participant to schedule a meeting.")

    all_profiles = {cal.person_key: cal for cal in list_calendars(db_path)}
    target_profiles: list[CalendarProfile] = []
    for key in unique_keys:
        profile = all_profiles.get(key)
        if profile is None:
            raise ValueError(f"Calendar not found: {key!r}")
        target_profiles.append(profile)

    conflicts: list[str] = []
    extra_blocks = blocked_intervals_by_person or {}
    for profile in target_profiles:
        conflict = _find_overlap_in_profile(profile, utc_start, utc_end)
        if conflict is not None:
            conflicts.append(f"{profile.name} ('{conflict.title}')")
            continue
        if profile.person_key in extra_blocks:
            (blk_start, blk_end), blk_label = extra_blocks[profile.person_key]
            if blk_start.astimezone(timezone.utc) < utc_end and blk_end.astimezone(timezone.utc) > utc_start:
                conflicts.append(f"{profile.name} ('{blk_label}')")

    if conflicts:
        joined = ", ".join(conflicts)
        raise ValueError(
            f"Cannot schedule two meetings in the same time slot — conflict for {joined}."
        )

    group_id = uuid.uuid4().hex
    clean_description = description.strip()
    with _connect(db_path) as conn:
        for profile in target_profiles:
            conn.execute(
                """
                INSERT INTO calendar_events (
                    calendar_id, title, start_utc, end_utc, kind, enabled,
                    description, created_by, meeting_group_id
                )
                VALUES (?, ?, ?, ?, 'meeting', 1, ?, ?, ?)
                """,
                (
                    profile.id,
                    clean_title,
                    utc_start.isoformat(),
                    utc_end.isoformat(),
                    clean_description,
                    created_by.strip(),
                    group_id,
                ),
            )

    return group_id, target_profiles


def get_event_with_owner(
    event_id: int,
    db_path: str | Path | None = None,
) -> tuple[CalendarEvent, str, str] | None:
    """Return `(event, owner_person_key, owner_name)` or `None` if not found."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT e.*, c.person_key AS owner_person_key, c.name AS owner_name
            FROM calendar_events e
            JOIN calendars c ON c.id = e.calendar_id
            WHERE e.id = ?
            """,
            (int(event_id),),
        ).fetchone()
    if row is None:
        return None
    return _row_to_event(row), str(row["owner_person_key"]), str(row["owner_name"])


def delete_calendar(person_key: str, db_path: str | Path | None = None) -> bool:
    """Delete an uploaded (non-default) calendar from SQLite."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM calendars WHERE person_key = ? AND is_default = 0",
            (person_key,),
        )
        return cur.rowcount > 0


def delete_event(event_id: int, db_path: str | Path | None = None) -> bool:
    """Remove a single calendar event by ID."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM calendar_events WHERE id = ?", (int(event_id),))
        return cur.rowcount > 0


def delete_meeting_group(meeting_group_id: str, db_path: str | Path | None = None) -> int:
    """Cancel all copies of a booked meeting across participant calendars."""
    if not meeting_group_id:
        return 0
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM calendar_events WHERE meeting_group_id = ?",
            (meeting_group_id,),
        )
        return int(cur.rowcount)


def _unfold_ics_lines(content: str) -> list[str]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    unfolded: list[str] = []
    for line in normalized.split("\n"):
        if (line.startswith(" ") or line.startswith("\t")) and unfolded:
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return unfolded


def _parse_ics_timestamp(
    raw_value: str,
    params: dict[str, str],
    default_zone: ZoneInfo,
) -> tuple[datetime, bool]:
    """Parse an ICS DTSTART/DTEND value into (utc_datetime, is_all_day)."""
    value = raw_value.strip()
    is_date = params.get("VALUE", "").upper() == "DATE" or bool(re.fullmatch(r"\d{8}", value))
    if is_date:
        parsed_day = datetime.strptime(value[:8], "%Y%m%d").date()
        return datetime.combine(parsed_day, time.min, default_zone).astimezone(timezone.utc), True

    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt, False

    tzid = params.get("TZID")
    zone = default_zone
    if tzid:
        try:
            zone = ZoneInfo(tzid)
        except ZoneInfoNotFoundError:
            zone = default_zone
    dt = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=zone)
    return dt.astimezone(timezone.utc), False


def _unescape_ics_text(text: str) -> str:
    return (
        text.replace("\\n", " ")
        .replace("\\N", " ")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def parse_ics_calendar(content: str, *, default_timezone: str = "UTC") -> ParsedCalendarPayload:
    """Parse an RFC 5545 .ics calendar string into metadata and UTC events."""
    fallback_zone = _validate_timezone(default_timezone)
    lines = _unfold_ics_lines(content)

    cal_name: str | None = None
    cal_tz: str | None = None
    in_event = False
    current: dict[str, tuple[str, dict[str, str]]] = {}
    parsed_events: list[ParsedEvent] = []

    # First pass for calendar-level X-WR-TIMEZONE / X-WR-CALNAME.
    for line in lines:
        if line.startswith("BEGIN:VEVENT"):
            break
        if ":" not in line:
            continue
        prop, val = line.split(":", 1)
        prop_name = prop.split(";", 1)[0].upper()
        if prop_name == "X-WR-CALNAME" and val.strip():
            cal_name = _unescape_ics_text(val)
        elif prop_name == "X-WR-TIMEZONE" and val.strip():
            try:
                _validate_timezone(val.strip())
                cal_tz = val.strip()
            except ValueError:
                pass

    active_zone = ZoneInfo(cal_tz) if cal_tz else fallback_zone

    for line in lines:
        stripped = line.strip()
        if stripped == "BEGIN:VEVENT":
            in_event = True
            current = {}
            continue
        if stripped == "END:VEVENT" and in_event:
            in_event = False
            if "DTSTART" in current:
                start_raw, start_params = current["DTSTART"]
                start_utc, is_all_day = _parse_ics_timestamp(start_raw, start_params, active_zone)
                if "DTEND" in current:
                    end_raw, end_params = current["DTEND"]
                    end_utc, _ = _parse_ics_timestamp(end_raw, end_params, active_zone)
                else:
                    end_utc = start_utc + (timedelta(days=1) if is_all_day else timedelta(minutes=30))
                if end_utc <= start_utc and is_all_day:
                    end_utc = start_utc + timedelta(days=1)
                if end_utc > start_utc:
                    summary = _unescape_ics_text(current.get("SUMMARY", ("Busy", {}))[0]) or "Busy"
                    description = _unescape_ics_text(current.get("DESCRIPTION", ("", {}))[0])
                    categories = current.get("CATEGORIES", ("", {}))[0]
                    kind = _infer_kind(summary, categories)
                    if is_all_day and kind == "meeting":
                        kind = "holiday"
                    parsed_events.append(
                        ParsedEvent(
                            title=summary,
                            start_utc=start_utc,
                            end_utc=end_utc,
                            kind=kind,
                            description=description,
                        )
                    )
            continue
        if not in_event or ":" not in line:
            continue

        head, val = line.split(":", 1)
        parts = head.split(";")
        prop_name = parts[0].upper()
        params: dict[str, str] = {}
        for part in parts[1:]:
            if "=" in part:
                k, v = part.split("=", 1)
                params[k.upper()] = v.strip('"')
        current[prop_name] = (val, params)

    inferred_name = None
    inferred_city = None
    if cal_name:
        match = re.match(r"^([^(]+?)\s*\(([^)-]+)", cal_name)
        if match:
            inferred_name = match.group(1).strip()
            inferred_city = match.group(2).strip()
        else:
            inferred_name = cal_name

    return ParsedCalendarPayload(
        person_key=None,
        name=inferred_name,
        city=inferred_city,
        timezone=cal_tz,
        shift_start_hour=None,
        shift_end_hour=None,
        events=tuple(parsed_events),
    )


def parse_json_calendar(content: str, *, default_timezone: str = "UTC") -> ParsedCalendarPayload:
    """Parse a JSON calendar file (object with metadata + events, or plain event list)."""
    raw = json.loads(content)
    if isinstance(raw, list):
        meta: dict = {}
        event_list = raw
    elif isinstance(raw, dict):
        meta = raw
        event_list = raw.get("events", [])
        if not isinstance(event_list, list):
            raise ValueError("JSON calendar 'events' field must be a list.")
    else:
        raise ValueError("JSON calendar must be an object or a list of events.")

    tz_name = meta.get("timezone") or default_timezone
    zone = _validate_timezone(tz_name)

    parsed_events: list[ParsedEvent] = []
    for item in event_list:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("summary") or "Busy").strip()
        if "date" in item and "start" not in item:
            start_utc = _parse_iso_datetime(str(item["date"]), zone)
            end_utc = start_utc + timedelta(days=1)
            default_kind = "holiday"
        elif "start" in item and "end" in item:
            start_utc = _parse_iso_datetime(str(item["start"]), zone)
            end_utc = _parse_iso_datetime(str(item["end"]), zone)
            default_kind = _infer_kind(title)
        else:
            continue
        if end_utc <= start_utc:
            continue
        kind = str(item.get("kind") or default_kind).lower()
        enabled = bool(item.get("enabled", True))
        description = str(item.get("description") or "").strip()
        parsed_events.append(
            ParsedEvent(
                title=title,
                start_utc=start_utc,
                end_utc=end_utc,
                kind=kind,
                enabled=enabled,
                description=description,
            )
        )

    return ParsedCalendarPayload(
        person_key=meta.get("person_key"),
        name=meta.get("name"),
        city=meta.get("city"),
        timezone=meta.get("timezone"),
        shift_start_hour=int(meta["shift_start_hour"]) if "shift_start_hour" in meta else None,
        shift_end_hour=int(meta["shift_end_hour"]) if "shift_end_hour" in meta else None,
        events=tuple(parsed_events),
    )


def _infer_from_filename(filename: str) -> tuple[str, str, str | None]:
    stem = Path(filename).stem
    tokens = [tok for tok in re.split(r"[^a-zA-Z0-9]+", stem) if tok]
    if not tokens:
        return "Guest", "Remote", None
    name = tokens[0].capitalize()
    city = tokens[1].capitalize() if len(tokens) > 1 else name
    tz_hint = None
    for tok in tokens:
        if tok.lower() in _CITY_TIMEZONE_HINTS:
            tz_hint = _CITY_TIMEZONE_HINTS[tok.lower()]
            break
    return name, city, tz_hint


def import_calendar_file(
    filename: str,
    raw_bytes: bytes,
    *,
    name: str | None = None,
    city: str | None = None,
    timezone_name: str | None = None,
    shift_start_hour: int | None = None,
    shift_end_hour: int | None = None,
    target_person_key: str | None = None,
    db_path: str | Path | None = None,
) -> tuple[CalendarProfile, int]:
    """Parse an uploaded .ics or .json calendar file and persist it in SQLite."""
    ext = Path(filename).suffix.lower()
    if ext not in {".ics", ".json"}:
        raise ValueError("Supported calendar formats are .ics (iCalendar) and .json.")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Calendar file must be UTF-8 encoded text.") from exc

    file_name_guess, file_city_guess, file_tz_guess = _infer_from_filename(filename)

    existing_target = get_calendar(target_person_key, db_path) if target_person_key else None
    fallback_tz = (
        (existing_target.timezone if existing_target else None)
        or timezone_name
        or file_tz_guess
        or "Europe/Bucharest"
    )

    if ext == ".ics":
        payload = parse_ics_calendar(text, default_timezone=fallback_tz)
    else:
        payload = parse_json_calendar(text, default_timezone=fallback_tz)

    if not payload.events:
        raise ValueError(f"No valid calendar events were found in {filename}.")

    if existing_target is not None:
        return upsert_calendar(
            person_key=existing_target.person_key,
            name=existing_target.name,
            city=existing_target.city,
            timezone_name=existing_target.timezone,
            shift_start_hour=existing_target.shift_start_hour,
            shift_end_hour=existing_target.shift_end_hour,
            source=ext.lstrip("."),
            events=payload.events,
            replace_events=False,
            db_path=db_path,
        )

    final_name = (name or "").strip() or payload.name or file_name_guess
    final_city = (city or "").strip() or payload.city or file_city_guess
    final_tz = (timezone_name or "").strip() or payload.timezone or file_tz_guess or "Europe/Bucharest"
    final_start = shift_start_hour if shift_start_hour is not None else (payload.shift_start_hour or 9)
    final_end = shift_end_hour if shift_end_hour is not None else (payload.shift_end_hour or 17)

    return upsert_calendar(
        person_key=payload.person_key,
        name=final_name,
        city=final_city,
        timezone_name=final_tz,
        shift_start_hour=final_start,
        shift_end_hour=final_end,
        source=ext.lstrip("."),
        events=payload.events,
        replace_events=False,
        db_path=db_path,
    )


def import_sample_calendar(
    sample_id: str,
    db_path: str | Path | None = None,
) -> tuple[CalendarProfile, int]:
    """Load one of the bundled sample .ics/.json files into the SQLite mock DB."""
    sample = next((item for item in SAMPLE_CATALOG if item["id"] == sample_id), None)
    if sample is None:
        raise ValueError(f"Unknown sample calendar: {sample_id!r}")
    sample_path = SAMPLE_DIR / sample["filename"]
    return import_calendar_file(
        sample["filename"],
        sample_path.read_bytes(),
        name=sample["name"],
        city=sample["city"],
        timezone_name=sample["timezone"],
        db_path=db_path,
    )
