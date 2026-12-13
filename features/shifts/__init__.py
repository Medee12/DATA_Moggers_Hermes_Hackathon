from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from core.demo import holiday_for, local_shift, next_working_shift_start, non_working_reason
from features.messages import _get_store
from features.shifts.domain import (
    DEFAULT_INTERVAL_ID,
    SESSION_DEMO_PHASE,
    SESSION_CLOCKED_OUT,
    SESSION_CLOCK_IN_AT,
    apply_activity_to_state,
    apply_clock_in_to_state,
    apply_clock_out_to_state,
    build_shift_view,
    resolve_shift_moment,
)

bp = Blueprint("shifts", __name__, url_prefix="/shifts", template_folder="templates")


def _scenario_param() -> str:
    return request.args.get("scenario", "overlap")


def _sync_messages_clock_state(team_key: str, *, clocked_off: bool, moment) -> None:
    """Keep the shared Messages SQLite store aligned with Shifts clock-in/out."""
    store = _get_store()
    if clocked_off:
        store.set_clocked_off(team_key, True, reference_moment=moment, clocked_in_override=False)
        return
    store.set_clocked_off(team_key, False, reference_moment=moment, clocked_in_override=True)
    store.release_held_messages(recipient_key=team_key, moment=moment)


@bp.get("", strict_slashes=False)
def index():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team, getattr(g, "demo_date", None))
    store = _get_store()
    session[SESSION_CLOCKED_OUT] = store.is_clocked_off(g.team.key)
    saved_clock_in = store.get_active_shift(g.team.key)
    if saved_clock_in and not session.get(SESSION_CLOCK_IN_AT):
        session[SESSION_CLOCK_IN_AT] = saved_clock_in
    not_started = not session[SESSION_CLOCKED_OUT] and not store.is_clocked_in_override(g.team.key)
    view = build_shift_view(session, g.team, now, consume_reminder=True)
    holiday_name = holiday_for(g.team, now)
    off_reason = non_working_reason(g.team, now)
    view["holiday_name"] = holiday_name
    view["off_reason"] = off_reason
    view["next_working_label"] = (
        f"{next_working_shift_start(g.team, now):%a %d %b · %H:%M %Z}"
        if off_reason
        else None
    )
    view["not_started"] = not_started
    clock_in_value = session.get(SESSION_CLOCK_IN_AT)
    activity_start = max(view["end"], datetime.fromisoformat(clock_in_value)) if clock_in_value else view["end"]
    view["can_simulate"] = now > activity_start
    session.modified = True
    return render_template(
        "shifts/index.html",
        view=view,
        start=view["start"],
        end=view["end"],
        remaining=view["remaining"],
    )


@bp.post("/simulate")
def simulate():
    if session.get(SESSION_DEMO_PHASE) == "real":
        abort(400, description="Choose demo time to simulate after-shift activity.")
    if not _get_store().is_clocked_in_override(g.team.key):
        abort(400, description="Clock in before simulating work.")
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team, getattr(g, "demo_date", None))
    _, shift_end = local_shift(g.team, now)
    clock_in_value = session.get(SESSION_CLOCK_IN_AT)
    activity_start = max(shift_end, datetime.fromisoformat(clock_in_value)) if clock_in_value else shift_end
    minutes = max(0, int((now - activity_start).total_seconds() // 60))
    if minutes == 0:
        abort(400, description="Choose a demo time after your scheduled shift.")
    apply_activity_to_state(
        session,
        g.team,
        minutes=minutes,
        interval_id=DEFAULT_INTERVAL_ID,
        source="simulated",
        tab_title="Work tab (Simulated)",
        moment=now,
    )
    session.modified = True
    return redirect(url_for("shifts.index"))


@bp.post("/clock-in")
def clock_in():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team, getattr(g, "demo_date", None))
    store = _get_store()
    if not store.is_clocked_in_override(g.team.key):
        apply_clock_in_to_state(session, g.team, now)
        store.start_shift(g.team.key, session[SESSION_CLOCK_IN_AT])
        _sync_messages_clock_state(g.team.key, clocked_off=False, moment=now)
    session.modified = True
    return redirect(url_for("shifts.index"))


@bp.post("/clock-out")
def clock_out():
    store = _get_store()
    if store.is_clocked_off(g.team.key):
        return redirect(url_for("shifts.index"))
    if not store.is_clocked_in_override(g.team.key):
        abort(400, description="Clock in before clocking out.")
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team, getattr(g, "demo_date", None))
    saved_clock_in = store.get_active_shift(g.team.key)
    if saved_clock_in and not session.get(SESSION_CLOCK_IN_AT):
        session[SESSION_CLOCK_IN_AT] = saved_clock_in
    overtime = apply_clock_out_to_state(session, g.team, now)
    work_date = now.astimezone(ZoneInfo(g.team.zone)).date().isoformat()
    if saved_clock_in:
        store.save_overtime(g.team.key, work_date, saved_clock_in, overtime, now.isoformat())
    _sync_messages_clock_state(g.team.key, clocked_off=True, moment=now)
    session.modified = True
    return redirect(url_for("shifts.index"))
