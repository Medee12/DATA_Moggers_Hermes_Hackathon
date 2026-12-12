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

from core.demo import HOME, SCENARIOS, get_snapshot, local_shift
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

_PHASE_FALLBACKS = {
    "planning": datetime(2026, 12, 9, 13, 55, tzinfo=timezone.utc),
    "after_five": datetime(2026, 12, 9, 15, 5, tzinfo=timezone.utc),
    "morning": datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc),
}


def _get_store() -> MessageStore:
    db_path = current_app.config.get("MESSAGES_DB_PATH") or os.environ.get("GOLDEN_HOUR_DB")
    return MessageStore(db_path)


def _resolve_now() -> datetime:
    phase = session.get("demo_phase") or request.args.get("scenario")
    key = phase if phase else "overlap"
    snap = get_snapshot(key)
    if key in _PHASE_FALLBACKS and snap == get_snapshot("overlap"):
        return _PHASE_FALLBACKS[key]
    return snap


def _scenario_arg() -> str | None:
    key = request.args.get("scenario") or request.form.get("scenario")
    return key if key in SCENARIOS else None


def _viewer_arg(valid_keys: set[str]) -> str | None:
    candidate = request.args.get("as") or request.form.get("as")
    return candidate if candidate in valid_keys else None


def _resolve_viewer(teams_by_key: dict[str, object]) -> str:
    explicit = _viewer_arg(set(teams_by_key))
    if explicit:
        return explicit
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
    if team.key == "cluj" and session.get("shift_clocked_out") and not store.is_clocked_in_override("cluj"):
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
        next_start = next_shift_start(team, now)
        next_local = next_start.astimezone(start.tzinfo)
        next_window = format_local_moment(next_start, team)
        next_window_short = f"{next_local:%a %H:%M} {next_local.tzname()}"
        team_statuses.append({
            "key": team.key,
            "name": names.get(team.key, team.key.title()),
            "city": team.city,
            "clock": f"{local_dt:%H:%M} {local_dt.tzname()}",
            "shift": f"{start:%H:%M}–{end:%H:%M}",
            "clocked_off": clocked_off,
            "on_shift": not clocked_off,
            "next_window": next_window,
            "next_window_short": next_window_short,
        })

    # Recipient inbox strictly excludes status='held' messages.
    inbox = store.list_inbox(viewer_key)
    digest_messages = [m for m in inbox if m["status"] == "digest"]
    delivered_messages = [m for m in inbox if m["status"] == "delivered"]
    sent_messages = store.list_sent(viewer_key)

    viewer_status = next((t for t in team_statuses if t["key"] == viewer_key), team_statuses[0])

    return {
        "viewer": viewer_status,
        "team_statuses": team_statuses,
        "inbox": inbox,
        "digest_messages": digest_messages,
        "delivered_messages": delivered_messages,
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
        if team_key == "cluj":
            session["shift_clocked_out"] = False
        released = store.release_held_messages(recipient_key=team_key)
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
    if team_key == "cluj":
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

    if session.get("shift_clocked_out") and not store.is_clocked_off("cluj") and not store.is_clocked_in_override("cluj"):
        store.set_clocked_off("cluj", True, reference_moment=now)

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
        explicit_viewer=_viewer_arg(set(teams_by_key)),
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
    payload = request.get_json(silent=True) or {}
    sender_key = str(payload.get("sender", ""))
    recipient_key = str(payload.get("recipient", ""))
    body = str(payload.get("body", ""))
    decision = payload.get("decision")
    if decision is not None:
        decision = str(decision)

    try:
        result = _process_send(store, now, sender_key, recipient_key, body, decision=decision)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = str(payload.get("as") or "")
    if viewer_key not in teams_by_key:
        viewer_key = _resolve_viewer(teams_by_key)

    return jsonify({
        "ok": True,
        **result,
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
    viewer_key = str(payload.get("as") or "")
    if viewer_key not in teams_by_key:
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
    session.pop("shift_clocked_out", None)
    session.pop("pending_send", None)
    session.pop("demo_phase", None)
    session.modified = True

    payload = request.get_json(silent=True) or {}
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer_key = str(payload.get("as") or "")
    if viewer_key not in teams_by_key:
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
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    team_key = request.form.get("team_key", "")

    try:
        result = _toggle_employee_availability(store, now, team_key)
        session["messages_notice"] = result["notice"]
    except ValueError as exc:
        session["messages_error"] = str(exc)

    session.modified = True
    return redirect(
        url_for(
            "messages.index",
            scenario=_scenario_arg(),
            **({"as": _viewer_arg(set(teams_by_key))} if _viewer_arg(set(teams_by_key)) else {}),
        )
    )


@bp.post("/compose")
def compose():
    now = _resolve_now()
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    sender_key = request.form.get("sender", "berlin")
    recipient_key = request.form.get("recipient", "cluj")
    body = request.form.get("body", "")

    try:
        result = _process_send(store, now, sender_key, recipient_key, body, decision=None)
    except ValueError as exc:
        session["messages_error"] = str(exc)
        return redirect(
            url_for(
                "messages.index",
                scenario=_scenario_arg(),
                **({"as": _viewer_arg(set(teams_by_key))} if _viewer_arg(set(teams_by_key)) else {}),
            )
        )

    if result["action"] == "ask_urgency":
        session["pending_send"] = result["pending"]
    else:
        session.pop("pending_send", None)
        session["messages_notice"] = result["notice"]
    session.modified = True
    return redirect(
        url_for(
            "messages.index",
            scenario=_scenario_arg(),
            **({"as": _viewer_arg(set(teams_by_key))} if _viewer_arg(set(teams_by_key)) else {}),
        )
    )


@bp.post("/compose/confirm")
def confirm_compose():
    pending = session.get("pending_send")
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    viewer = _viewer_arg(set(teams_by_key))
    redirect_kwargs = {"scenario": _scenario_arg()}
    if viewer:
        redirect_kwargs["as"] = viewer

    if not pending:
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
            str(pending["sender_key"]),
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


@bp.post("/reset")
def reset_demo():
    store = _get_store()
    teams_by_key = {t.key: t for t in store.get_team_directory()}
    store.reset_messages()
    session.pop("shift_clocked_out", None)
    session.pop("pending_send", None)
    session.pop("demo_phase", None)
    session["messages_notice"] = "Messaging state reset."
    session.modified = True
    viewer = _viewer_arg(set(teams_by_key))
    redirect_kwargs = {"scenario": _scenario_arg()}
    if viewer:
        redirect_kwargs["as"] = viewer
    return redirect(url_for("messages.index", **redirect_kwargs))
