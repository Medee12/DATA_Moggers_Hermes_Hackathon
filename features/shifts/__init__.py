from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from core.demo import local_shift
from features.messages import _get_store
from features.shifts.domain import (
    DEFAULT_INTERVAL_ID,
    SESSION_DEMO_PHASE,
    SESSION_CLOCKED_OUT,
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
    store.release_held_messages(recipient_key=team_key)


@bp.get("", strict_slashes=False)
def index():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team)
    session[SESSION_CLOCKED_OUT] = _get_store().is_clocked_off(g.team.key)
    view = build_shift_view(session, g.team, now, consume_reminder=True)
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
    if _get_store().is_clocked_off(g.team.key):
        abort(400, description="Clock in before simulating work.")
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team)
    _, shift_end = local_shift(g.team, now)
    minutes = max(0, int((now - shift_end).total_seconds() // 60))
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
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team)
    changed = apply_clock_in_to_state(session, g.team, now)
    if changed or _get_store().is_clocked_off(g.team.key):
        _sync_messages_clock_state(g.team.key, clocked_off=False, moment=now)
    session.modified = True
    return redirect(url_for("shifts.index"))


@bp.post("/clock-out")
def clock_out():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE), g.clock_team)
    apply_clock_out_to_state(session, g.team, now)
    _sync_messages_clock_state(g.team.key, clocked_off=True, moment=now)
    session.modified = True
    return redirect(url_for("shifts.index"))
