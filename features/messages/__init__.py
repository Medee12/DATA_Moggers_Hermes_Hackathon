"""Messages blueprint: SQLite-backed in-app messaging with live 2s polling and Windows toasts."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from uuid import uuid4

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from core.demo import HOME, SCENARIOS, get_snapshot, holiday_for, local_shift, non_working_reason
from features.messages.domain import (
    evaluate_send,
    format_local_moment,
    is_on_shift,
    next_shift_start,
    resolve_pending_send,
)
from features.messages.notifier import show_windows_toast
from features.messages.store import MessageStore

bp = Blueprint("messages", __name__, url_prefix="/messages", template_folder="templates")

def _get_store() -> MessageStore:
    db_path = current_app.config.get("MESSAGES_DB_PATH") or os.environ.get("GOLDEN_HOUR_DB")
    return MessageStore(db_path)


def _resolve_now() -> datetime:
    phase = session.get("demo_phase") or request.args.get("scenario")
    return get_snapshot(phase, g.clock_team, getattr(g, "demo_date", None))


def _scenario_arg() -> str | None:
    key = request.args.get("scenario") or request.form.get("scenario")
    return key if key in SCENARIOS else None


def _resolve_viewer(teams_by_key: dict[str, object]) -> str:
    """Return the strictly enforced key for the currently logged-in user."""
    active_key = g.team.key if getattr(g, "team", None) else "cluj"
    if active_key in teams_by_key:
        return active_key
    return next(iter(teams_by_key))


def _notify_desktop(title: str, message: str, urgent: bool = False) -> None:
    if current_app.config.get("TESTING"):
        toasts = current_app.config.setdefault("TEST_TOASTS", [])
        toasts.append({"title": title, "message": message, "urgent": urgent})
        return
    show_windows_toast(title, message, urgent=urgent)


def _is_effective_clocked_off(store: MessageStore, team, now: datetime) -> bool:
    if store.is_clocked_off(team.key):
        return True
    if team.key == g.team.key and session.get("shift_clocked_out") and not store.is_clocked_in_override(team.key):
        return True
    if is_on_shift(team, now):
        return False
    return not store.is_clocked_in_override(team.key)


def _build_state(store: MessageStore, now: datetime, viewer_key: str) -> dict[str, object]:
    teams = store.get_team_directory()
    names = store.get_team_names()

    team_statuses: list[dict[str, object]] = []
    for team in teams:
        start, end = local_shift(team, now)
        local_dt = now.astimezone(start.tzinfo)
        clocked_off = _is_effective_clocked_off(store, team, now)
        holiday_name = holiday_for(team, now)
        off_reason = non_working_reason(team, now)
        off_badge = (
            f"Public holiday · {holiday_name}"
            if holiday_name
            else (off_reason or "")
        )
        if store.is_clocked_off(team.key):
            status_label = off_badge or "Clocked out"
        elif store.is_clocked_in_override(team.key):
            status_label = "Clocked in"
        elif off_badge:
            status_label = off_badge
        else:
            status_label = "Scheduled off duty" if clocked_off else "Scheduled on duty"
        next_start = next_shift_start(team, now)
        next_local = next_start.astimezone(start.tzinfo)
        next_window = format_local_moment(next_start, team)
        next_window_short = f"{next_local:%a %H:%M} {next_local.tzname()}"
        team_statuses.append({
            "key": team.key,
            "name": names.get(team.key, team.key.title()),
            "city": team.city,
            "clock": f"{local_dt:%H:%M} {local_dt.tzname()}",
            "shift": off_reason if off_reason else f"{start:%H:%M}–{end:%H:%M}",
            "holiday": holiday_name,
            "off_reason": off_reason,
            "clocked_off": clocked_off,
            "status_label": status_label,
            "on_shift": not clocked_off,
            "next_window": next_window,
            "next_window_short": next_window_short,
        })

    # Recipient inbox strictly excludes status='held' and deleted messages.
    inbox = store.list_inbox(viewer_key)
    digest_messages = [m for m in inbox if m["status"] == "digest"]
    delivered_messages = [m for m in inbox if m["status"] == "delivered"]
    sent_messages = store.list_sent(viewer_key)
    unread_count = sum(1 for m in inbox if not m["is_read"])

    viewer_status = next((t for t in team_statuses if t["key"] == viewer_key), team_statuses[0])

    return {
        "viewer": viewer_status,
        "team_statuses": team_statuses,
        "inbox": inbox,
        "digest_messages": digest_messages,
        "delivered_messages": delivered_messages,
        "unread_count": unread_count,
        "sent": sent_messages,
        "cluj_next_shift": format_local_moment(next_shift_start(HOME, now), HOME),
        "synced_at": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
    }


def _process_send(
    store: MessageStore,
    now: datetime,
    sender_key: str,
    recipient_key: str,
    body: str,
    decision: str | None = None,
) -> dict[str, object]:
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    names = store.get_team_names()
    recipient_team = teams_by_key.get(recipient_key)
    recipient_off = (
        _is_effective_clocked_off(store, recipient_team, now)
        if recipient_team is not None
        else False
    )

    evaluated = evaluate_send(
        sender_key,
        recipient_key,
        body,
        now,
        uuid4().hex[:8],
        recipient_clocked_off=recipient_off,
        teams_by_key=teams_by_key,
        names_by_key=names,
    )

    if evaluated["action"] == "deliver_now":
        msg = evaluated["message"]
        store.add_message(msg)
        _notify_desktop(
            f"New message from {msg['sender_name']}",
            str(msg["body"]),
            urgent=False,
        )
        return {
            "action": "delivered",
            "message": msg,
            "notice": str(msg["delivery_note"]),
        }

    pending = evaluated["pending"]
    if decision is None:
        return {
            "action": "ask_urgency",
            "pending": pending,
        }

    normalized = decision.strip().lower()
    if normalized == "routine":
        normalized = "standard"
    if normalized not in ("standard", "urgent"):
        raise ValueError("Choose Send as Standard (held until shift) or Mark as Urgent (deliver now).")

    is_urgent = normalized == "urgent"
    finalized = resolve_pending_send(pending, is_urgent=is_urgent)
    store.add_message(finalized)

    if is_urgent:
        _notify_desktop(
            f"URGENT · Message from {finalized['sender_name']}",
            str(finalized["body"]),
            urgent=True,
        )
        return {
            "action": "urgent_delivered",
            "message": finalized,
            "notice": str(finalized["delivery_note"]),
        }

    # Standard message while recipient is clocked off: kept hidden in SQLite with status='held' and no toast.
    return {
        "action": "held",
        "message": finalized,
        "notice": str(finalized["delivery_note"]),
    }


def _toggle_employee_availability(store: MessageStore, now: datetime, team_key: str) -> dict[str, object]:
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    names = store.get_team_names()
    if team_key not in teams_by_key:
        raise ValueError("Unknown employee.")

    team = teams_by_key[team_key]
    display_name = names.get(team_key, team_key.title())
    currently_off = _is_effective_clocked_off(store, team, now)

    if currently_off:
        store.set_clocked_off(team_key, False, reference_moment=now, clocked_in_override=True)
        if team_key == g.team.key:
            session["shift_clocked_out"] = False
        released = store.release_held_messages(recipient_key=team_key, moment=now)
        count = len(released)
        if count > 0:
            plural = "message" if count == 1 else "messages"
            _notify_desktop(
                f"Morning Digest · {display_name}",
                f"You have {count} held {plural} from while you were clocked off",
                urgent=False,
            )
            notice = (
                f"{display_name} resumed shift. Released {count} held {plural} into Morning Digest."
            )
        else:
            notice = f"{display_name} resumed shift and is now Clocked In."
        return {"clocked_off": False, "released_count": count, "notice": notice}

    store.set_clocked_off(team_key, True, reference_moment=now, clocked_in_override=False)
    if team_key == g.team.key:
        session["shift_clocked_out"] = True
    return {
        "clocked_off": True,
        "released_count": 0,
        "notice": f"{display_name} is now Clocked Off. Standard messages will be held until shift.",
    }


@bp.get("", strict_slashes=False)
def index():
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}

    if session.get("shift_clocked_out") and not store.is_clocked_off(g.team.key) and not store.is_clocked_in_override(g.team.key):
        store.set_clocked_off(g.team.key, True, reference_moment=now)

    viewer_key = _resolve_viewer(teams_by_key)
    state = _build_state(store, now, viewer_key)

    default_sender = viewer_key
    default_recipient = next(
        (t["key"] for t in state["team_statuses"] if t["key"] != default_sender),
        default_sender,
    )

    return render_template(
        "messages/index.html",
        state=state,
        viewer_key=viewer_key,
        default_sender=default_sender,
        default_recipient=default_recipient,
        pending_prompt=session.get("pending_send"),
        composer_notice=session.pop("messages_notice", None),
        composer_error=session.pop("messages_error", None),
    )


@bp.get("/api/state")
def api_state():
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)
    return jsonify(_build_state(store, now, viewer_key))


@bp.post("/api/send")
def api_send():
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    names = store.get_team_names()
    viewer_key = _resolve_viewer(teams_by_key)

    payload = request.get_json(silent=True) or {}
    requested_sender = str(payload.get("sender") or "").strip()
    if requested_sender and requested_sender != viewer_key:
        viewer_name = names.get(viewer_key, viewer_key.title())
        return jsonify({
            "ok": False,
            "error": f"You can only send messages as {viewer_name}.",
        }), 403

    sender_key = viewer_key
    recipient_key = str(payload.get("recipient", ""))
    body = str(payload.get("body", ""))
    decision = payload.get("decision")
    if decision is not None:
        decision = str(decision)

    try:
        result = _process_send(store, now, sender_key, recipient_key, body, decision=decision)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    return jsonify({
        "ok": True,
        **result,
        "state": _build_state(store, now, viewer_key),
    })


@bp.post("/api/inbox/<message_id>/read")
def api_set_read(message_id: str):
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)
    payload = request.get_json(silent=True) or {}
    is_read = bool(payload.get("is_read", True))

    try:
        updated = store.set_message_read(message_id, viewer_key, is_read=is_read)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404

    notice = "Marked message as read." if is_read else "Marked message as unread."
    return jsonify({
        "ok": True,
        "message": updated,
        "notice": notice,
        "state": _build_state(store, now, viewer_key),
    })


@bp.post("/api/inbox/<message_id>/delete")
def api_delete_inbox_message(message_id: str):
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)

    try:
        store.delete_inbox_message(message_id, viewer_key)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404

    return jsonify({
        "ok": True,
        "notice": "Message deleted from inbox.",
        "state": _build_state(store, now, viewer_key),
    })


@bp.post("/api/availability")
def api_availability():
    now = _resolve_now()
    store = _get_store()
    payload = request.get_json(silent=True) or {}
    team_key = str(payload.get("team_key", ""))

    try:
        result = _toggle_employee_availability(store, now, team_key)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    session.modified = True
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)

    return jsonify({
        "ok": True,
        **result,
        "state": _build_state(store, now, viewer_key),
    })


@bp.post("/api/reset")
def api_reset():
    now = _resolve_now()
    store = _get_store()
    store.reset_messages()
    for key in list(session):
        if key.startswith("shift_"):
            session.pop(key)
    session.pop("pending_send", None)
    session.pop("demo_phase", None)
    session.modified = True

    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)

    return jsonify({
        "ok": True,
        "notice": "Messaging state reset.",
        "state": _build_state(store, now, viewer_key),
    })


@bp.post("/availability")
def toggle_availability():
    now = _resolve_now()
    store = _get_store()
    team_key = request.form.get("team_key", "")

    try:
        result = _toggle_employee_availability(store, now, team_key)
        session["messages_notice"] = result["notice"]
    except ValueError as exc:
        session["messages_error"] = str(exc)

    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_arg()))


@bp.post("/compose")
def compose():
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    names = store.get_team_names()
    viewer_key = _resolve_viewer(teams_by_key)
    requested_sender = request.form.get("sender", "").strip()
    if requested_sender and requested_sender != viewer_key:
        viewer_name = names.get(viewer_key, viewer_key.title())
        session["messages_error"] = f"You can only send messages as {viewer_name}."
        session.modified = True
        return redirect(url_for("messages.index", scenario=_scenario_arg()))

    sender_key = viewer_key
    recipient_key = request.form.get("recipient", "")
    body = request.form.get("body", "")

    try:
        result = _process_send(store, now, sender_key, recipient_key, body, decision=None)
    except ValueError as exc:
        session["messages_error"] = str(exc)
        return redirect(url_for("messages.index", scenario=_scenario_arg()))

    if result["action"] == "ask_urgency":
        session["pending_send"] = result["pending"]
    else:
        session.pop("pending_send", None)
        session["messages_notice"] = result["notice"]
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_arg()))


@bp.post("/compose/confirm")
def confirm_compose():
    pending = session.get("pending_send")
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    names = store.get_team_names()
    viewer_key = _resolve_viewer(teams_by_key)
    redirect_kwargs = {"scenario": _scenario_arg()}

    if not pending:
        return redirect(url_for("messages.index", **redirect_kwargs))

    if str(pending.get("sender_key", "")) != viewer_key:
        session.pop("pending_send", None)
        viewer_name = names.get(viewer_key, viewer_key.title())
        session["messages_error"] = f"You can only send messages as {viewer_name}."
        session.modified = True
        return redirect(url_for("messages.index", **redirect_kwargs))

    decision = request.form.get("decision", "")
    if decision == "cancel":
        session.pop("pending_send", None)
        session["messages_notice"] = "Message cancelled."
        session.modified = True
        return redirect(url_for("messages.index", **redirect_kwargs))

    now = _resolve_now()
    try:
        result = _process_send(
            store,
            now,
            viewer_key,
            str(pending["recipient_key"]),
            str(pending["body"]),
            decision=decision,
        )
    except ValueError as exc:
        session["messages_error"] = str(exc)
        return redirect(url_for("messages.index", **redirect_kwargs))

    session.pop("pending_send", None)
    session["messages_notice"] = result["notice"]
    session.modified = True
    return redirect(url_for("messages.index", **redirect_kwargs))


@bp.post("/inbox/<message_id>/read")
def mark_inbox_read(message_id: str):
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)
    raw = (request.form.get("is_read") or "true").strip().lower()
    is_read = raw in ("1", "true", "yes", "on")

    try:
        store.set_message_read(message_id, viewer_key, is_read=is_read)
        session["messages_notice"] = "Marked message as read." if is_read else "Marked message as unread."
    except ValueError as exc:
        session["messages_error"] = str(exc)

    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_arg()))


@bp.post("/inbox/<message_id>/delete")
def delete_inbox_message(message_id: str):
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = _resolve_viewer(teams_by_key)

    try:
        store.delete_inbox_message(message_id, viewer_key)
        session["messages_notice"] = "Message deleted from inbox."
    except ValueError as exc:
        session["messages_error"] = str(exc)

    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_arg()))


@bp.post("/reset")
def reset_demo():
    store = _get_store()
    store.reset_messages()
    for key in list(session):
        if key.startswith("shift_"):
            session.pop(key)
    session.pop("pending_send", None)
    session.pop("demo_phase", None)
    session["messages_notice"] = "Messaging state reset."
    session.modified = True
    return redirect(url_for("messages.index", scenario=_scenario_arg()))
