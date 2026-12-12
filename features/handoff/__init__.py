from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from core.demo import get_snapshot
from features.handoff.domain import Update, acknowledge_handoff, get_digest
from features.messages import _get_store

# Fictional completed work for each demo profile on 9 December 2026.
DEMO_COMPLETIONS = (
    Update(101, "Ana", "Reviewed the turbine cooling test.", "", datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)),
    Update(102, "Luca", "Verified the gateway after the patch.", "", datetime(2026, 12, 9, 11, 0, tzinfo=timezone.utc)),
    Update(103, "Sam", "Checked the line monitor.", "", datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)),
)

# Fictional completed-task counts for the three previous workdays.
DEMO_HISTORY = {
    "Ana": (2, 1, 2),
    "Luca": (1, 1, 3),
    "Sam": (2, 2, 1),
}

bp = Blueprint("handoff", __name__, url_prefix="/handoff", template_folder="templates")


def current_moment():
    return get_snapshot(session.get("demo_phase"), g.clock_team)


@bp.get("", strict_slashes=False)
def index():
    now = current_moment()
    zone = ZoneInfo(g.team.zone)
    local_now = now.astimezone(zone)
    report_date = local_now.date()
    if session.get("demo_phase") == "morning":
        report_date -= timedelta(days=1)

    store = _get_store()
    digest = get_digest(now)
    acknowledgments = store.handoff_acknowledgments()
    for item in digest:
        item["local_time"] = item["timestamp"].astimezone(zone)
        item["acknowledged_by"] = acknowledgments.get(item["id"])

    completed = [
        task for task in DEMO_COMPLETIONS
        if task.owner == g.first_name
        and task.timestamp_utc.astimezone(zone).date() == report_date
        and task.timestamp_utc <= now
    ]
    best_hour = None
    comparison = None
    if report_date.isoformat() == "2026-12-09":
        if completed:
            hours = [task.timestamp_utc.astimezone(zone).hour for task in completed]
            most_completed = max(hours.count(hour) for hour in set(hours))
            best_hour = [
                f"{hour:02d}:00–{(hour + 1) % 24:02d}:00"
                for hour in sorted(set(hours)) if hours.count(hour) == most_completed
            ]
        previous = DEMO_HISTORY.get(g.first_name, ())
        if previous:
            average = sum(previous) / len(previous)
            comparison = {
                "count": len(completed),
                "average": round(average, 1),
                "percent": round((len(completed) - average) / average * 100) if average else None,
            }
    messages = store.list_messages(recipient_key=g.team.key)
    held_count = sum(1 for msg in messages if msg["off_work"] and not msg["urgent"])
    urgent_count = sum(1 for msg in messages if msg["off_work"] and msg["urgent"])
    return render_template(
        "handoff/index.html",
        demo_now=local_now,
        digest=digest,
        report_date=report_date,
        completed=completed,
        best_hour=best_hour,
        comparison=comparison,
        overtime=store.get_overtime(g.team.key, report_date.isoformat()),
        held_count=held_count,
        urgent_count=urgent_count,
    )


@bp.post("/acknowledge/<int:update_id>")
def acknowledge(update_id):
    available_ids = {item["id"] for item in get_digest(current_moment())}
    if update_id not in available_ids:
        abort(404)
    store = _get_store()
    acknowledged = acknowledge_handoff(set(store.handoff_acknowledgments()), update_id)
    if update_id in acknowledged:
        store.acknowledge_update(update_id, g.first_name)
    return redirect(url_for("handoff.index", scenario=session.get("demo_phase")))
