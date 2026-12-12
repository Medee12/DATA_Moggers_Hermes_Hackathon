"""Flask blueprint for Person 3 (Planner · Golden hour screen + mock calendar DB)."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    current_app,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from core.demo import HOME, get_snapshot
from features.planner.calendar_db import (
    COMMON_TIMEZONES,
    SAMPLE_CATALOG,
    add_event_to_calendar,
    delete_calendar,
    delete_event,
    import_calendar_file,
    import_sample_calendar,
    list_calendars,
    reset_db,
)
from features.planner.domain import (
    ALLOWED_DURATIONS,
    MEETING_DURATION_MINUTES,
    plan_meeting_from_calendars,
    resolve_search_start,
)

bp = Blueprint("planner", __name__, url_prefix="/planner", template_folder="templates")


def _db_path():
    return current_app.config.get("PLANNER_DB_PATH")


def _active_phase() -> str | None:
    return session.get("demo_phase") or request.args.get("scenario")


def _redirect_planner():
    target_scenario = (
        request.form.get("scenario")
        or request.args.get("scenario")
        or session.get("demo_phase")
    )
    if target_scenario:
        return redirect(url_for("planner.index", scenario=target_scenario))
    return redirect(url_for("planner.index"))


def _set_notice(text: str, is_error: bool = False) -> None:
    session["planner_notice"] = {"text": text, "error": bool(is_error)}


def _selected_keys_for(all_calendars) -> list[str]:
    valid_keys = [cal.person_key for cal in all_calendars]
    stored = session.get("planner_selected")
    if isinstance(stored, list):
        filtered = [key for key in stored if key in valid_keys]
        if filtered:
            return filtered
    defaults = [cal.person_key for cal in all_calendars if cal.is_default]
    return defaults or valid_keys


@bp.get("", strict_slashes=False)
def index():
    db_path = _db_path()
    all_calendars = list_calendars(db_path)
    selected_keys = _selected_keys_for(all_calendars)
    selected_set = set(selected_keys)
    selected_calendars = [cal for cal in all_calendars if cal.person_key in selected_set]

    raw_duration = session.get("planner_duration", MEETING_DURATION_MINUTES)
    duration = raw_duration if raw_duration in ALLOWED_DURATIONS else MEETING_DURATION_MINUTES
    search_full_day = bool(session.get("planner_full_day", False))
    focus_enabled = bool(session.get("focus_enabled", False))

    phase = _active_phase()
    snapshot = get_snapshot(phase)
    search_start = resolve_search_start(phase, snapshot)

    result = plan_meeting_from_calendars(
        search_start,
        calendars=selected_calendars,
        duration_minutes=duration,
        focus_enabled=focus_enabled,
        search_full_day=search_full_day,
    )

    active_team = getattr(g, "team", None) or HOME
    active_zone = ZoneInfo(active_team.zone)
    active_local_now = search_start.astimezone(active_zone)
    primary_slot = result.slot_for(active_team.key) or (
        result.local_slots[0] if result.local_slots else None
    )
    notice = session.pop("planner_notice", None)

    return render_template(
        "planner/index.html",
        result=result,
        primary_slot=primary_slot,
        active_team=active_team,
        demo_date=active_local_now.strftime("%A, %d %B %Y"),
        demo_iso_date=active_local_now.date().isoformat(),
        search_clock=active_local_now.strftime("%H:%M %Z"),
        all_calendars=all_calendars,
        selected_keys=selected_set,
        allowed_durations=ALLOWED_DURATIONS,
        common_timezones=COMMON_TIMEZONES,
        sample_catalog=SAMPLE_CATALOG,
        notice=notice,
    )


@bp.post("/focus")
def toggle_focus():
    raw_value = request.form.get("focus_enabled")
    if raw_value is None:
        session["focus_enabled"] = not bool(session.get("focus_enabled", False))
    else:
        session["focus_enabled"] = raw_value.lower() in {"1", "true", "on", "yes"}
    return _redirect_planner()


@bp.post("/filter")
def update_filter():
    all_calendars = list_calendars(_db_path())
    valid_keys = {cal.person_key for cal in all_calendars}
    chosen = [key for key in request.form.getlist("calendars") if key in valid_keys]
    if not chosen:
        _set_notice("Select at least one calendar to calculate available slots.", is_error=True)
        return _redirect_planner()

    session["planner_selected"] = chosen
    try:
        duration = int(request.form.get("duration", MEETING_DURATION_MINUTES))
    except ValueError:
        duration = MEETING_DURATION_MINUTES
    session["planner_duration"] = (
        duration if duration in ALLOWED_DURATIONS else MEETING_DURATION_MINUTES
    )
    session["planner_full_day"] = request.form.get("search_scope") == "full_day"
    return _redirect_planner()


@bp.post("/calendars/upload")
def upload_calendar():
    db_path = _db_path()
    files = [
        item
        for item in request.files.getlist("calendar_files")
        if item and item.filename
    ]
    if not files:
        single = request.files.get("calendar_file")
        if single and single.filename:
            files = [single]

    if not files:
        _set_notice("Choose one or more .ics or .json calendar files to upload.", is_error=True)
        return _redirect_planner()

    name = request.form.get("name") or None
    city = request.form.get("city") or None
    timezone_name = request.form.get("timezone") or None
    target_key = request.form.get("target_person_key") or None

    shift_start = None
    shift_end = None
    try:
        if request.form.get("shift_start_hour"):
            shift_start = int(request.form["shift_start_hour"])
        if request.form.get("shift_end_hour"):
            shift_end = int(request.form["shift_end_hour"])
    except ValueError:
        _set_notice("Shift hours must be whole numbers between 0 and 24.", is_error=True)
        return _redirect_planner()

    multi_file = len(files) > 1
    imported_profiles = []
    total_events = 0
    try:
        for uploaded in files:
            profile, count = import_calendar_file(
                uploaded.filename,
                uploaded.read(),
                name=None if multi_file else name,
                city=None if multi_file else city,
                timezone_name=None if multi_file else timezone_name,
                shift_start_hour=shift_start,
                shift_end_hour=shift_end,
                target_person_key=target_key if target_key and not multi_file else None,
                db_path=db_path,
            )
            imported_profiles.append(profile)
            total_events += count
    except ValueError as exc:
        _set_notice(str(exc), is_error=True)
        return _redirect_planner()

    all_calendars = list_calendars(db_path)
    selected = list(_selected_keys_for(all_calendars))
    for profile in imported_profiles:
        if profile.person_key not in selected:
            selected.append(profile.person_key)
    session["planner_selected"] = selected

    names = ", ".join(f"{p.name} ({p.city})" for p in imported_profiles)
    _set_notice(f"Loaded {names} into the mock SQLite calendar database ({total_events} event(s)).")
    return _redirect_planner()


@bp.post("/calendars/sample")
def load_sample():
    db_path = _db_path()
    sample_id = request.form.get("sample_id", "")
    try:
        profile, count = import_sample_calendar(sample_id, db_path=db_path)
    except ValueError as exc:
        _set_notice(str(exc), is_error=True)
        return _redirect_planner()

    all_calendars = list_calendars(db_path)
    selected = list(_selected_keys_for(all_calendars))
    if profile.person_key not in selected:
        selected.append(profile.person_key)
    session["planner_selected"] = selected

    _set_notice(
        f"Imported sample calendar for {profile.name} ({profile.city}) into SQLite ({count} new event(s))."
    )
    return _redirect_planner()


@bp.post("/calendars/<person_key>/delete")
def remove_calendar(person_key: str):
    db_path = _db_path()
    if delete_calendar(person_key, db_path=db_path):
        selected = session.get("planner_selected")
        if isinstance(selected, list):
            session["planner_selected"] = [key for key in selected if key != person_key]
        _set_notice(f"Removed uploaded calendar '{person_key}' from the mock database.")
    else:
        _set_notice("Default team calendars cannot be deleted; uncheck them instead.", is_error=True)
    return _redirect_planner()


@bp.post("/events/add")
def add_event():
    db_path = _db_path()
    person_key = request.form.get("person_key", "")
    title = request.form.get("title", "")
    event_date = request.form.get("event_date", "2026-12-09")
    start_clock = request.form.get("start_time", "16:00")
    end_clock = request.form.get("end_time", "16:30")
    kind = request.form.get("kind", "meeting")

    if kind == "holiday":
        start_local = f"{event_date}T00:00:00"
        end_local = f"{event_date}T23:59:00"
        title = title.strip() or "National Holiday"
    else:
        start_local = f"{event_date}T{start_clock}:00"
        end_local = f"{event_date}T{end_clock}:00"

    try:
        event = add_event_to_calendar(
            person_key,
            title=title,
            start_local=start_local,
            end_local=end_local,
            kind=kind,
            db_path=db_path,
        )
    except ValueError as exc:
        _set_notice(str(exc), is_error=True)
        return _redirect_planner()

    _set_notice(f"Added '{event.title}' to calendar and recomputed available slots.")
    return _redirect_planner()


@bp.post("/events/<int:event_id>/delete")
def remove_event(event_id: int):
    if delete_event(event_id, db_path=_db_path()):
        _set_notice("Removed calendar event and recomputed available slots.")
    return _redirect_planner()


@bp.post("/calendars/reset")
def reset_calendars():
    reset_db(_db_path())
    session.pop("planner_selected", None)
    session.pop("planner_duration", None)
    session.pop("planner_full_day", None)
    session["focus_enabled"] = False
    _set_notice("Reset mock calendar database to the default Ana, Luca, and Sam calendars.")
    return _redirect_planner()
