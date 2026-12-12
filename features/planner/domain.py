"""Scheduling rules for Golden Hour's three-city meeting planner.

Pure, timezone-aware domain helpers owned by Person 3 (Agent A).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from core.demo import (
    DEMO_NAMES,
    HOME,
    TEAMS,
    Team,
    holiday_for,
    local_shift,
    non_working_reason,
    shared_window,
    weekend_for,
)
from features.planner.calendar_db import CalendarProfile

MEETING_DURATION_MINUTES = 30
ALLOWED_DURATIONS = (15, 30, 45, 60)
PARTICIPANTS = DEMO_NAMES
ANA_TEAM_KEY = HOME.key
ANA_FOCUS_START = time(16, 0)
ANA_FOCUS_END = time(16, 30)
GUIDED_START_LOCAL = time(15, 55)
DEMO_GUIDED_START = datetime(2026, 12, 9, 13, 55, tzinfo=timezone.utc)

_EXACT_SNAPSHOT_PHASES = frozenset({"planning", "closing", "overtime", "after_five", "morning", "real"})


@dataclass(frozen=True)
class LocalSlot:
    """A meeting or overlap interval projected onto one participant's local clock."""

    team_key: str
    participant: str
    city: str
    zone_name: str
    start: datetime
    end: datetime
    shift_start: datetime
    shift_end: datetime

    @property
    def time_range(self) -> str:
        return f"{self.start:%H:%M}–{self.end:%H:%M}"

    @property
    def labeled_range(self) -> str:
        return f"{self.start:%H:%M}–{self.end:%H:%M} {self.zone_name}"

    @property
    def local_date(self) -> str:
        return self.start.strftime("%a, %d %b %Y")

    @property
    def shift_label(self) -> str:
        return f"{self.shift_start:%H:%M}–{self.shift_end:%H:%M}"

    @property
    def finishes_by_shift_end(self) -> bool:
        return self.end <= self.shift_end


@dataclass(frozen=True)
class PlannerResult:
    """Computed meeting recommendation and supporting local schedule context."""

    slot: tuple[datetime, datetime] | None
    local_slots: tuple[LocalSlot, ...]
    shared_overlap: tuple[datetime, datetime] | None
    shared_local_ranges: tuple[LocalSlot, ...]
    focus_block: tuple[datetime, datetime]
    focus_enabled: bool
    duration_minutes: int
    search_start: datetime

    @property
    def has_slot(self) -> bool:
        return self.slot is not None

    @property
    def focus_label(self) -> str:
        start, end = self.focus_block
        return f"{start:%H:%M}–{end:%H:%M} {start.tzname()}"

    def slot_for(self, team_key: str) -> LocalSlot | None:
        return next((item for item in self.local_slots if item.team_key == team_key), None)


def _ensure_aware(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Planner scheduling requires timezone-aware datetimes.")
    return moment


def guided_start_for(moment: datetime) -> datetime:
    """Return 15:55 Cluj local time (as UTC) for the given instant's Cluj workday."""
    aware = _ensure_aware(moment)
    cluj_zone = ZoneInfo(HOME.zone)
    day = aware.astimezone(cluj_zone).date()
    return datetime.combine(day, GUIDED_START_LOCAL, cluj_zone).astimezone(timezone.utc)


def ana_focus_block(moment: datetime) -> tuple[datetime, datetime]:
    """Return Ana's 16:00-16:30 Cluj local focus block for the given instant's day."""
    aware = _ensure_aware(moment)
    cluj_zone = ZoneInfo(HOME.zone)
    day = aware.astimezone(cluj_zone).date()
    return (
        datetime.combine(day, ANA_FOCUS_START, cluj_zone),
        datetime.combine(day, ANA_FOCUS_END, cluj_zone),
    )


def resolve_search_start(phase: str | None, snapshot: datetime) -> datetime:
    """Choose the earliest instant to search from for the active demo phase.

    Shift-relative scenarios use the selected employee's exact snapshot.
    The shared overlap example also includes the earlier 15:55 Cluj planning
    point so the focus-block demonstration can show both possible slots.
    """
    aware = _ensure_aware(snapshot)
    if phase in _EXACT_SNAPSHOT_PHASES:
        return aware
    return min(aware, guided_start_for(aware))


def subtract_intervals(
    window: tuple[datetime, datetime],
    blocked: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Subtract blocked aware intervals from a candidate window."""
    win_start, win_end = _ensure_aware(window[0]), _ensure_aware(window[1])
    if win_start >= win_end:
        return []

    clipped: list[tuple[datetime, datetime]] = []
    for raw_start, raw_end in blocked:
        start, end = _ensure_aware(raw_start), _ensure_aware(raw_end)
        if end <= win_start or start >= win_end or start >= end:
            continue
        clipped.append((max(start, win_start), min(end, win_end)))

    if not clipped:
        return [(win_start, win_end)]

    clipped.sort(key=lambda pair: pair[0])
    merged: list[tuple[datetime, datetime]] = [clipped[0]]
    for start, end in clipped[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))

    free: list[tuple[datetime, datetime]] = []
    cursor = win_start
    for block_start, block_end in merged:
        if cursor < block_start:
            free.append((cursor, block_start))
        cursor = max(cursor, block_end)
    if cursor < win_end:
        free.append((cursor, win_end))
    return free


def find_earliest_slot(
    search_start: datetime = DEMO_GUIDED_START,
    *,
    teams: Sequence[Team] = TEAMS,
    duration_minutes: int = MEETING_DURATION_MINUTES,
    focus_enabled: bool = False,
    extra_blocked: Sequence[tuple[datetime, datetime]] = (),
) -> tuple[datetime, datetime] | None:
    """Find the earliest shared slot of length `duration_minutes` at or after `search_start`.

    Compares timezone-aware instants across all provided teams' local shifts and
    excludes Ana's 16:00-16:30 Cluj focus block when `focus_enabled` is True.
    Returns a UTC `(start, end)` pair or `None` when no slot fits.
    """
    aware_start = _ensure_aware(search_start)
    if duration_minutes <= 0 or not teams:
        return None

    windows = [local_shift(team, aware_start) for team in teams]
    overlap = shared_window(windows)
    if overlap is None:
        return None

    candidate_start = max(overlap[0], aware_start)
    candidate_end = overlap[1]
    if candidate_start >= candidate_end:
        return None

    blocked: list[tuple[datetime, datetime]] = list(extra_blocked)
    if focus_enabled and any(team.key == ANA_TEAM_KEY for team in teams):
        blocked.append(ana_focus_block(aware_start))

    duration = timedelta(minutes=duration_minutes)
    for free_start, free_end in subtract_intervals((candidate_start, candidate_end), blocked):
        if free_end - free_start >= duration:
            slot_start = free_start.astimezone(timezone.utc)
            slot_end = (free_start + duration).astimezone(timezone.utc)
            return (slot_start, slot_end)

    return None


def project_interval_to_teams(
    interval: tuple[datetime, datetime],
    teams: Sequence[Team] = TEAMS,
) -> tuple[LocalSlot, ...]:
    """Project a timezone-aware `(start, end)` pair onto each team's local clock."""
    start, end = _ensure_aware(interval[0]), _ensure_aware(interval[1])
    projected: list[LocalSlot] = []
    for team in teams:
        zone = ZoneInfo(team.zone)
        local_start = start.astimezone(zone)
        local_end = end.astimezone(zone)
        shift_start, shift_end = local_shift(team, start)
        projected.append(
            LocalSlot(
                team_key=team.key,
                participant=PARTICIPANTS.get(team.key, team.city),
                city=team.city,
                zone_name=local_start.tzname() or team.zone,
                start=local_start,
                end=local_end,
                shift_start=shift_start,
                shift_end=shift_end,
            )
        )
    return tuple(projected)


def plan_meeting(
    search_start: datetime = DEMO_GUIDED_START,
    *,
    teams: Sequence[Team] = TEAMS,
    duration_minutes: int = MEETING_DURATION_MINUTES,
    focus_enabled: bool = False,
    extra_blocked: Sequence[tuple[datetime, datetime]] = (),
) -> PlannerResult:
    """Compute the earliest valid slot and local clock projections for the Planner UI."""
    aware_start = _ensure_aware(search_start)
    windows = [local_shift(team, aware_start) for team in teams] if teams else []
    overlap = shared_window(windows) if windows else None
    slot = find_earliest_slot(
        aware_start,
        teams=teams,
        duration_minutes=duration_minutes,
        focus_enabled=focus_enabled,
        extra_blocked=extra_blocked,
    )
    return PlannerResult(
        slot=slot,
        local_slots=project_interval_to_teams(slot, teams) if slot else (),
        shared_overlap=overlap,
        shared_local_ranges=project_interval_to_teams(overlap, teams) if overlap else (),
        focus_block=ana_focus_block(aware_start),
        focus_enabled=bool(focus_enabled),
        duration_minutes=duration_minutes,
        search_start=aware_start,
    )


@dataclass(frozen=True)
class LocalCalendarEvent:
    """One calendar event projected onto its owner's local clock for display."""

    id: int
    title: str
    kind: str
    start: datetime
    end: datetime
    enabled: bool
    is_all_day: bool = False
    description: str = ""
    created_by: str = ""
    meeting_group_id: str = ""
    is_ana_focus: bool = False

    @property
    def time_label(self) -> str:
        if self.is_all_day:
            return f"All day · {self.start:%a, %d %b}"
        return f"{self.start:%H:%M}–{self.end:%H:%M} {self.start.tzname()}"


@dataclass(frozen=True)
class CalendarDaySummary:
    """One selected participant's shift and busy events on the target workday."""

    profile: CalendarProfile
    shift_start: datetime
    shift_end: datetime
    events: tuple[LocalCalendarEvent, ...]

    @property
    def shift_label(self) -> str:
        return f"{self.shift_start:%H:%M}–{self.shift_end:%H:%M} {self.shift_start.tzname()}"

    @property
    def active_event_count(self) -> int:
        return sum(1 for item in self.events if item.enabled)

    @property
    def has_holiday(self) -> bool:
        return any(item.enabled and item.kind == "holiday" for item in self.events)

    @property
    def has_weekend(self) -> bool:
        return any(item.enabled and item.kind == "weekend" for item in self.events)


@dataclass(frozen=True)
class SlotOption:
    """One available meeting slot projected across all selected calendars."""

    start_utc: datetime
    end_utc: datetime
    local_slots: tuple[LocalSlot, ...]

    def slot_for(self, person_key: str) -> LocalSlot | None:
        return next((item for item in self.local_slots if item.team_key == person_key), None)


@dataclass(frozen=True)
class CalendarPlannerResult:
    """Full calendar-backed slot calculation for the interactive Planner screen."""

    calendars: tuple[CalendarProfile, ...]
    day_summaries: tuple[CalendarDaySummary, ...]
    available_slots: tuple[SlotOption, ...]
    shared_overlap: tuple[datetime, datetime] | None
    shared_local_ranges: tuple[LocalSlot, ...]
    focus_block: tuple[datetime, datetime]
    focus_enabled: bool
    duration_minutes: int
    search_start: datetime
    search_full_day: bool

    @property
    def has_slot(self) -> bool:
        return bool(self.available_slots)

    @property
    def first_slot(self) -> SlotOption | None:
        return self.available_slots[0] if self.available_slots else None

    @property
    def local_slots(self) -> tuple[LocalSlot, ...]:
        return self.available_slots[0].local_slots if self.available_slots else ()

    @property
    def focus_label(self) -> str:
        start, end = self.focus_block
        return f"{start:%H:%M}–{end:%H:%M} {start.tzname()}"

    def slot_for(self, person_key: str) -> LocalSlot | None:
        return self.available_slots[0].slot_for(person_key) if self.available_slots else None


def _profile_to_team(profile: CalendarProfile) -> Team:
    return Team(
        key=profile.person_key,
        city=profile.city,
        zone=profile.timezone,
        start_hour=profile.shift_start_hour,
        end_hour=profile.shift_end_hour,
    )


def project_interval_to_calendars(
    interval: tuple[datetime, datetime],
    calendars: Sequence[CalendarProfile],
) -> tuple[LocalSlot, ...]:
    """Project an aware (start, end) pair onto each selected CalendarProfile."""
    start, end = _ensure_aware(interval[0]), _ensure_aware(interval[1])
    projected: list[LocalSlot] = []
    for profile in calendars:
        zone = ZoneInfo(profile.timezone)
        local_start = start.astimezone(zone)
        local_end = end.astimezone(zone)
        shift_start, shift_end = local_shift(_profile_to_team(profile), start)
        projected.append(
            LocalSlot(
                team_key=profile.person_key,
                participant=profile.name,
                city=profile.city,
                zone_name=local_start.tzname() or profile.timezone,
                start=local_start,
                end=local_end,
                shift_start=shift_start,
                shift_end=shift_end,
            )
        )
    return tuple(projected)


def find_available_slots(
    search_start: datetime = DEMO_GUIDED_START,
    *,
    calendars: Sequence[CalendarProfile],
    duration_minutes: int = MEETING_DURATION_MINUTES,
    focus_enabled: bool = False,
    search_full_day: bool = False,
) -> tuple[tuple[datetime, datetime], ...]:
    """Find all non-overlapping slots of `duration_minutes` open across every calendar."""
    aware_start = _ensure_aware(search_start)
    if duration_minutes <= 0 or not calendars:
        return ()

    windows = [local_shift(_profile_to_team(profile), aware_start) for profile in calendars]
    overlap = shared_window(windows)
    if overlap is None:
        return ()

    candidate_start = overlap[0] if search_full_day else max(overlap[0], aware_start)
    candidate_end = overlap[1]
    if candidate_start >= candidate_end:
        return ()

    blocked: list[tuple[datetime, datetime]] = []
    for profile in calendars:
        team = _profile_to_team(profile)
        if non_working_reason(team, aware_start):
            zone = ZoneInfo(profile.timezone)
            day_start = datetime.combine(aware_start.astimezone(zone).date(), time.min, zone)
            blocked.append((day_start, day_start + timedelta(days=1)))
        for ev in profile.events:
            if ev.enabled:
                blocked.append((ev.start_utc, ev.end_utc))
    if focus_enabled and any(profile.person_key == ANA_TEAM_KEY for profile in calendars):
        blocked.append(ana_focus_block(aware_start))

    duration = timedelta(minutes=duration_minutes)
    slots: list[tuple[datetime, datetime]] = []
    for free_start, free_end in subtract_intervals((candidate_start, candidate_end), blocked):
        cursor = free_start
        while cursor + duration <= free_end:
            slots.append(
                (cursor.astimezone(timezone.utc), (cursor + duration).astimezone(timezone.utc))
            )
            cursor += duration
    return tuple(slots)


def plan_meeting_from_calendars(
    search_start: datetime = DEMO_GUIDED_START,
    *,
    calendars: Sequence[CalendarProfile],
    duration_minutes: int = MEETING_DURATION_MINUTES,
    focus_enabled: bool = False,
    search_full_day: bool = False,
) -> CalendarPlannerResult:
    """Compute all available slots and per-person calendar schedules for the UI."""
    aware_start = _ensure_aware(search_start)
    selected = tuple(calendars)
    windows = [local_shift(_profile_to_team(profile), aware_start) for profile in selected]
    overlap = shared_window(windows) if windows else None

    raw_slots = find_available_slots(
        aware_start,
        calendars=selected,
        duration_minutes=duration_minutes,
        focus_enabled=focus_enabled,
        search_full_day=search_full_day,
    )
    slot_options = tuple(
        SlotOption(
            start_utc=slot_start,
            end_utc=slot_end,
            local_slots=project_interval_to_calendars((slot_start, slot_end), selected),
        )
        for slot_start, slot_end in raw_slots
    )

    focus_start, focus_end = ana_focus_block(aware_start)
    day_summaries: list[CalendarDaySummary] = []
    for profile, (shift_start, shift_end) in zip(selected, windows):
        zone = ZoneInfo(profile.timezone)
        day_start = datetime.combine(shift_start.date(), time.min, zone)
        day_end = day_start + timedelta(days=1)
        local_events: list[LocalCalendarEvent] = []
        team = _profile_to_team(profile)
        country_holiday = holiday_for(team, aware_start)
        weekend_label = weekend_for(team, aware_start)
        if country_holiday:
            local_events.append(
                LocalCalendarEvent(
                    id=0,
                    title=country_holiday,
                    kind="holiday",
                    start=day_start,
                    end=day_end,
                    enabled=True,
                    is_all_day=True,
                    description="National public holiday — automatically off duty.",
                )
            )
        elif weekend_label:
            local_events.append(
                LocalCalendarEvent(
                    id=0,
                    title=weekend_label,
                    kind="weekend",
                    start=day_start,
                    end=day_end,
                    enabled=True,
                    is_all_day=True,
                    description="Non-working weekend day — no shifts scheduled.",
                )
            )
        for ev in profile.events:
            ev_start = ev.start_utc.astimezone(zone)
            ev_end = ev.end_utc.astimezone(zone)
            if ev_end <= day_start or ev_start >= day_end:
                continue
            is_ana_focus = (
                profile.person_key == ANA_TEAM_KEY
                and ev.kind == "focus"
                and ev_start == focus_start
                and ev_end == focus_end
            )
            effective_enabled = bool(focus_enabled) if is_ana_focus else ev.enabled
            is_all_day = (ev_end - ev_start) >= timedelta(hours=23)
            local_events.append(
                LocalCalendarEvent(
                    id=ev.id,
                    title=ev.title,
                    kind=ev.kind,
                    start=ev_start,
                    end=ev_end,
                    enabled=effective_enabled,
                    is_all_day=is_all_day,
                    description=ev.description,
                    created_by=ev.created_by,
                    meeting_group_id=ev.meeting_group_id,
                    is_ana_focus=is_ana_focus,
                )
            )
        day_summaries.append(
            CalendarDaySummary(
                profile=profile,
                shift_start=shift_start,
                shift_end=shift_end,
                events=tuple(local_events),
            )
        )

    return CalendarPlannerResult(
        calendars=selected,
        day_summaries=tuple(day_summaries),
        available_slots=slot_options,
        shared_overlap=overlap,
        shared_local_ranges=project_interval_to_calendars(overlap, selected) if overlap else (),
        focus_block=(focus_start, focus_end),
        focus_enabled=bool(focus_enabled),
        duration_minutes=duration_minutes,
        search_start=aware_start,
        search_full_day=bool(search_full_day),
    )
