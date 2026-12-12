"""Messages blueprint: SQLite-backed quiet delivery, Break-Glass override, and Teams webhook."""

from datetime import datetime, timezone
import os
from uuid import uuid4

from flask import Blueprint, current_app, g, redirect, render_template, request, session, url_for

from core.demo import HOME, SCENARIOS, TEAMS, get_snapshot, local_shift
from features.messages.domain import (
    DEMO_NAMES,
    MESSAGE_FIXTURES,
    TEAMS_BY_KEY,
    evaluate_teams_send,
    format_local_moment,
    is_on_shift,
    next_shift_start,
    release_morning_batch,
    resolve_pending_teams,
    send_fixture,
    summarize_statuses,
)
from features.messages.store import MessageStore, post_teams_webhook

bp = Blueprint("messages", __name__, url_prefix="/messages", template_folder="templates")

_PHASE_FALLBACKS = {
    "planning": datetime(2026, 12, 9, 13, 55, tzinfo=timezone.utc),
    "after_five": datetime(2026, 12, 9, 15, 5, tzinfo=timezone.utc),
    "morning": datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc),
}


def _get_store() -> MessageStore:
    db_path = current_app.config.get("MESSAGES_DB_PATH") or os.environ.get("GOLDEN_HOUR_DB")
    return MessageStore(db_path)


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


def _is_clocked_off(store: MessageStore, team_key: str) -> bool:
    return store.is_clocked_off(team_key) or (
        team_key == "cluj" and bool(session.get("shift_clocked_out"))
    )


def _deliver_immediate(store: MessageStore, msg: dict[str, object]) -> str:
    webhook_url = store.get_webhook_url()
    webhook_status = ""
    if webhook_url:
        prefix = "URGENT BREAK-GLASS" if msg.get("urgent") else "Teams"
        ok, status_text = post_teams_webhook(
            webhook_url,
            f"{prefix} · {msg['sender_name']} -> {msg['recipient_name']}",
            str(msg["body"]),
        )
        webhook_status = status_text if ok else f"Webhook skipped: {status_text}"
    store.add_message(msg, webhook_status=webhook_status, pc_notified=False)
    return webhook_status


@bp.get("", strict_slashes=False)
def index():
    now = _resolve_now()
    store = _get_store()

    # Keep Shifts' session["shift_clocked_out"] mirrored into SQLite for the desktop daemon.
    if session.get("shift_clocked_out") and not store.is_clocked_off("cluj"):
        store.set_clocked_off("cluj", True, reference_moment=now)

    ana_clocked_off = _is_clocked_off(store, "cluj")
    working = is_on_shift(HOME, now) and not ana_clocked_off
    next_window_label = format_local_moment(next_shift_start(HOME, now), HOME)

    status_map = session.get("message_status", {})
    summary = summarize_statuses(status_map)

    custom_queued = store.list_messages(status="queued")
    custom_immediate = store.list_messages(status="immediate")
    custom_morning = store.list_messages(status="morning")

    team_statuses = []
    for team in TEAMS:
        start, end = local_shift(team, now)
        local_dt = now.astimezone(start.tzinfo)
        clocked_off = _is_clocked_off(store, team.key)
        on_shift_now = start <= now < end
        team_statuses.append({
            "key": team.key,
            "name": DEMO_NAMES[team.key],
            "city": team.city,
            "clock": f"{local_dt:%H:%M} {local_dt.tzname()}",
            "shift": f"{start:%H:%M}–{end:%H:%M}",
            "on_shift": on_shift_now and not clocked_off,
            "clocked_off": clocked_off,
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
        webhook_url=store.get_webhook_url(),
        db_path=str(store.db_path),
        pending_prompt=session.get("pending_teams_prompt"),
        custom_queued=custom_queued,
        custom_immediate=custom_immediate,
        custom_morning=custom_morning,
        composer_notice=session.pop("messages_notice", None),
        composer_error=session.pop("messages_error", None),
    )


@bp.post("/webhook")
def save_webhook():
    store = _get_store()
    url = request.form.get("webhook_url", "").strip()
    store.set_webhook_url(url)
    session["messages_notice"] = (
        "Saved Teams Workflows webhook URL to shared SQLite state."
        if url else "Cleared Teams Workflows webhook URL."
    )
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/send/<fixture_id>")
def send_sample(fixture_id: str):
    now = _resolve_now()
    store = _get_store()
    try:
        updated = send_fixture(
            session.get("message_status", {}),
            fixture_id,
            now,
            HOME,
            clocked_out=_is_clocked_off(store, "cluj"),
        )
    except ValueError:
        session["messages_error"] = "Unknown sample message."
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    session["message_status"] = updated
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/availability")
def toggle_availability():
    now = _resolve_now()
    store = _get_store()
    team_key = request.form.get("team_key", "")
    if team_key not in TEAMS_BY_KEY:
        session["messages_error"] = "Unknown employee."
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    currently_off = store.is_clocked_off(team_key)
    if currently_off:
        store.set_clocked_off(team_key, False, reference_moment=now)
        released = store.release_queued_messages(now=now, recipient_key=team_key)
        if team_key == "cluj":
            session["shift_clocked_out"] = False
        extra = (
            f" Released {len(released)} queued message(s) in shift-start digest."
            if released else ""
        )
        session["messages_notice"] = f"{DEMO_NAMES[team_key]} resumed shift in SQLite.{extra}"
    else:
        store.set_clocked_off(team_key, True, reference_moment=now)
        if team_key == "cluj":
            session["shift_clocked_out"] = True
        session["messages_notice"] = (
            f"{DEMO_NAMES[team_key]} clocked off in SQLite. Routine alerts are now silenced."
        )

    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/next-workday")
def next_workday():
    now = _resolve_now()
    store = _get_store()
    session["message_status"] = release_morning_batch(session.get("message_status", {}))
    store.clear_all_clock_offs(reference_moment=now)
    released = store.release_queued_messages(now=now, force_release=True)
    session["shift_clocked_out"] = False
    session["demo_phase"] = "morning"
    session["messages_notice"] = (
        f"Advanced to Thu 10 Dec · 09:00 EET. Delivered shift-start digest "
        f"({len(released)} queued custom message(s) + routine fixtures)."
    )
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))


@bp.post("/compose")
def compose():
    now = _resolve_now()
    store = _get_store()
    sender_key = request.form.get("sender", "berlin")
    recipient_key = request.form.get("recipient", "cluj")
    body = request.form.get("body", "")

    try:
        result = evaluate_teams_send(
            sender_key,
            recipient_key,
            body,
            now,
            uuid4().hex[:8],
            recipient_clocked_out=_is_clocked_off(store, recipient_key),
        )
    except ValueError as exc:
        session["messages_error"] = str(exc)
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    if result["action"] == "deliver_now":
        msg = result["message"]
        webhook_status = _deliver_immediate(store, msg)
        session.pop("pending_teams_prompt", None)
        suffix = f" ({webhook_status})" if webhook_status else ""
        session["messages_notice"] = f"{msg['delivery_note']}{suffix}"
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
        session["messages_notice"] = "Message cancelled before notifying the recipient."
        session.modified = True
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    if decision not in ("urgent", "routine"):
        session["messages_error"] = "Choose whether to hold the message or Mark as Urgent (Break-Glass)."
        return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))

    store = _get_store()
    is_urgent = decision == "urgent"
    finalized = resolve_pending_teams(pending, is_urgent=is_urgent)

    if is_urgent:
        webhook_status = _deliver_immediate(store, finalized)
        suffix = f" ({webhook_status})" if webhook_status else ""
        session["messages_notice"] = f"Break-Glass override sent: {finalized['delivery_note']}{suffix}"
    else:
        store.add_message(finalized, webhook_status="Held in SQLite until shift start", pc_notified=False)
        session["messages_notice"] = finalized["delivery_note"]

    session.pop("pending_teams_prompt", None)
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_redirect_arg()))
