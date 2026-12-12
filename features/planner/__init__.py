"""Flask blueprint for Person 3 (Planner · Golden hour screen)."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from flask import Blueprint, g, redirect, render_template, request, session, url_for

from core.demo import HOME, TEAMS, get_snapshot
from features.planner.domain import (
    MEETING_DURATION_MINUTES,
    plan_meeting,
    resolve_search_start,
)

bp = Blueprint("planner", __name__, url_prefix="/planner", template_folder="templates")


def _active_phase() -> str | None:
    return session.get("demo_phase") or request.args.get("scenario")


@bp.get("", strict_slashes=False)
def index():
    phase = _active_phase()
    snapshot = get_snapshot(phase)
    search_start = resolve_search_start(phase, snapshot)
    focus_enabled = bool(session.get("focus_enabled", False))

    result = plan_meeting(
        search_start,
        teams=TEAMS,
        duration_minutes=MEETING_DURATION_MINUTES,
        focus_enabled=focus_enabled,
    )

    active_team = getattr(g, "team", None) or HOME
    active_zone = ZoneInfo(active_team.zone)
    active_local_now = search_start.astimezone(active_zone)
    primary_slot = result.slot_for(active_team.key) or (
        result.local_slots[0] if result.local_slots else None
    )

    return render_template(
        "planner/index.html",
        result=result,
        primary_slot=primary_slot,
        active_team=active_team,
        demo_date=active_local_now.strftime("%A, %d %B %Y"),
        search_clock=active_local_now.strftime("%H:%M %Z"),
    )


@bp.post("/focus")
def toggle_focus():
    raw_value = request.form.get("focus_enabled")
    if raw_value is None:
        session["focus_enabled"] = not bool(session.get("focus_enabled", False))
    else:
        session["focus_enabled"] = raw_value.lower() in {"1", "true", "on", "yes"}

    target_scenario = (
        request.form.get("scenario")
        or request.args.get("scenario")
        or session.get("demo_phase")
    )
    if target_scenario:
        return redirect(url_for("planner.index", scenario=target_scenario))
    return redirect(url_for("planner.index"))
