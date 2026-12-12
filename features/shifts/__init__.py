from flask import Blueprint, g, jsonify, redirect, render_template, request, session, url_for

from core.demo import HOME
from features.shifts.domain import (
    DEFAULT_INTERVAL_ID,
    SESSION_DEMO_PHASE,
    SIMULATED_AFTER_SHIFT_MINUTES,
    apply_activity_to_state,
    apply_clock_in_to_state,
    apply_clock_out_to_state,
    build_shift_view,
    resolve_shift_moment,
)

bp = Blueprint("shifts", __name__, template_folder="templates")


def _scenario_param() -> str:
    return request.args.get("scenario", "overlap")


@bp.get("/shifts", strict_slashes=False)
def index():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE))
    view = build_shift_view(session, g.team, now, consume_reminder=True)
    session.modified = True
    return render_template(
        "shifts/index.html",
        view=view,
        start=view["start"],
        end=view["end"],
        remaining=view["remaining"],
    )


@bp.post("/shifts/simulate")
def simulate():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, "after_five")
    apply_activity_to_state(
        session,
        g.team,
        minutes=SIMULATED_AFTER_SHIFT_MINUTES,
        interval_id=DEFAULT_INTERVAL_ID,
        source="simulated",
        tab_title="Work tab (Simulated)",
        moment=now,
    )
    session.modified = True
    return redirect(url_for("shifts.index", scenario=scenario))


@bp.post("/shifts/clock-in")
def clock_in():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE))
    apply_clock_in_to_state(session, g.team, now)
    session.modified = True
    return redirect(url_for("shifts.index", scenario=scenario))


@bp.post("/shifts/clock-out")
def clock_out():
    scenario = _scenario_param()
    now = resolve_shift_moment(scenario, session.get(SESSION_DEMO_PHASE))
    apply_clock_out_to_state(session, g.team, now)
    session.modified = True
    return redirect(url_for("shifts.index", scenario=scenario))


@bp.post("/api/activity")
def api_activity():
    payload = request.get_json(silent=True)
    if payload is None:
        payload = request.form.to_dict()
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    raw_minutes = payload.get("minutes", payload.get("active_minutes", SIMULATED_AFTER_SHIFT_MINUTES))
    try:
        minutes = int(raw_minutes)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "minutes must be an integer."}), 400
    if minutes < 0:
        return jsonify({"ok": False, "error": "minutes must be non-negative."}), 400

    source = str(payload.get("source", "teams_web")).strip() or "teams_web"
    tab_title = str(payload.get("tab_title", payload.get("tab", "Microsoft Teams (Web)"))).strip()
    if not tab_title:
        tab_title = "Microsoft Teams (Web)"
    interval_id = str(payload.get("interval_id", DEFAULT_INTERVAL_ID)).strip() or DEFAULT_INTERVAL_ID
    category = payload.get("category")
    if category is not None:
        category = str(category).strip()

    team = getattr(g, "team", None) or HOME
    now = resolve_shift_moment(request.args.get("scenario"), session.get(SESSION_DEMO_PHASE) or "after_five")
    result = apply_activity_to_state(
        session,
        team,
        minutes=minutes,
        interval_id=interval_id,
        source=source,
        tab_title=tab_title,
        moment=now,
        category=category,
    )
    session.modified = True
    return jsonify({
        "ok": True,
        "team": team.key,
        "clocked_in": not result["clocked_out"],
        "clocked_out": result["clocked_out"],
        "active_minutes": result["active_minutes"],
        "breakdown": result["breakdown"],
        "recorded_overtime_minutes": result["overtime_minutes"],
        "reminder_triggered": result["reminder_triggered"],
        "reminder_fired": result["reminder_fired"],
        "reminder_message": result["reminder_message"],
        "demo_phase": session.get(SESSION_DEMO_PHASE),
        "source": source,
        "simulated": source == "simulated",
    })
