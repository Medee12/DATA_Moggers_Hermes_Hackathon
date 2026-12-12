"""Messages blueprint: quiet delivery queue, morning batch, and Teams off-hours filter."""

from datetime import datetime, timezone
from uuid import uuid4

from flask import Blueprint, g, redirect, render_template, request, session, url_for

from core.demo import HOME, SCENARIOS, TEAMS, get_snapshot, local_shift
from features.messages.domain import (
    DEMO_NAMES,
    MESSAGE_FIXTURES,
    evaluate_teams_send,
    format_local_moment,
    is_on_shift,
    next_shift_start,
    release_custom_morning_messages,
    release_morning_batch,
    resolve_pending_teams,
    send_fixture,
    summarize_statuses,
)

bp = Blueprint("messages", __name__, url_prefix="/messages", template_folder="templates")

_PHASE_FALLBACKS = {
    "planning": datetime(2026, 12, 9, 13, 55, tzinfo=timezone.utc),
    "after_five": datetime(2026, 12, 9, 15, 5, tzinfo=timezone.utc),
    "morning": datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc),
}


def _resolve_phase_key() -> str:
    phase = session.get("demo_phase") or request.args.get("scenario")
    return phase if phase else "overlap"


def _resolve_now() -> datetime:
    key = _resolve_phase_key()
    snap = get_snapshot(key)
    if key in _PHASE_FALLBACKS and snap == get_snapshot("overlap"):
        return _PHASE_FALLBACKS[key]
    return snap


def _scenario_redirect_arg() -> str | None:
    key = request.args.get("scenario")
    return key if key in SCENARIOS else None


@bp.get("", strict_slashes=False)
def index():
    now = _resolve_now()
    working = is_on_shift(HOME, now)
    next_window_label = format_local_moment(next_shift_start(HOME, now), HOME)

    status_map = session.get("message_status", {})
    summary = summarize_statuses(status_map)

    custom_messages = session.get("custom_teams_messages", [])
    custom_queued = [m for m in custom_messages if m.get("status") == "queued"]
    custom_immediate = [m for m in custom_messages if m.get("status") == "immediate"]
    custom_morning = [m for m in custom_messages if m.get("status") == "morning"]

    team_statuses = []
    for team in TEAMS:
        start, end = local_shift(team, now)
        local_dt = now.astimezone(start.tzinfo)
        team_statuses.append({
            "key": team.key,
            "name": DEMO_NAMES[team.key],
            "city": team.city,
            "clock": f"{local_dt:%H:%M} {local_dt.tzname()}",
            "shift": f"{start:%H:%M}–{end:%H:%M}",
            "on_shift": start <= now < end,
            "next_window": format_local_moment(next_shift_start(team, now), team),
        })

    active_key = g.team.key if getattr(g, "team", None) else "cluj"
    default_sender = "berlin" if active_key == "cluj" else active_key

    return render_template(
        "messages/index.html",
        working=working,
        cluj_clock=format_local_moment(now, HOME),
        next_window_label=next_window_label,
        demo_phase=_resolve_phase_key(),
        fixtures=MESSAGE_FIXTURES,
        status_map=status_map,
        summary=summary,
        team_statuses=team_statuses,
        default_sender=default_sender,
        default_recipient="cluj",
        pending_prompt=session.get("pending_teams_prompt"),
        custom_queued=custom_queued,
        custom_immediate=custom_immediate,
        custom_morning=custom_morning,
        composer_notice=session.pop("messages_notice", None),
        composer_error=session.pop("messages_error", None),
    )


@bp.post("/send/<fixture_id>")
def send_sample(fixture_id: str):
    now = _resolve_now()
    try:
        updated = send_fixture(session.get("message_status", {}), fixture_id, now, HOME)
    except ValueError:
        session["messages_error"] = "Unknown sample message."
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    session["message_status"] = updated
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/next-workday")
def next_workday():
    session["message_status"] = release_morning_batch(session.get("message_status", {}))
    session["custom_teams_messages"] = release_custom_morning_messages(
        session.get("custom_teams_messages", []),
        force_release=True,
    )
    session["demo_phase"] = "morning"
    session["messages_notice"] = (
        "Advanced to Thu 10 Dec · 09:00 EET. Queued routine items arrived in the morning inbox."
    )
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/compose")
def compose():
    now = _resolve_now()
    sender_key = request.form.get("sender", "berlin")
    recipient_key = request.form.get("recipient", "cluj")
    body = request.form.get("body", "")

    try:
        result = evaluate_teams_send(sender_key, recipient_key, body, now, uuid4().hex[:8])
    except ValueError as exc:
        session["messages_error"] = str(exc)
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    if result["action"] == "deliver_now":
        messages = list(session.get("custom_teams_messages", []))
        messages.append(result["message"])
        session["custom_teams_messages"] = messages
        session.pop("pending_teams_prompt", None)
        session["messages_notice"] = result["message"]["delivery_note"]
    else:
        session["pending_teams_prompt"] = result["pending"]
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/compose/confirm")
def confirm_compose():
    pending = session.get("pending_teams_prompt")
    if not pending:
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    decision = request.form.get("decision", "")
    if decision == "cancel":
        session.pop("pending_teams_prompt", None)
        session["messages_notice"] = "Teams message cancelled before notifying the recipient."
        session.modified = True
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    if decision not in ("urgent", "routine"):
        session["messages_error"] = "Choose whether the off-hours Teams message is urgent or routine."
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    finalized = resolve_pending_teams(pending, is_urgent=(decision == "urgent"))
    messages = list(session.get("custom_teams_messages", []))
    messages.append(finalized)
    session["custom_teams_messages"] = messages
    session.pop("pending_teams_prompt", None)
    session["messages_notice"] = finalized["delivery_note"]
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))
