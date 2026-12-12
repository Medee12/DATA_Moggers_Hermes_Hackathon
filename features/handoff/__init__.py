from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from core.demo import TEAMS, get_snapshot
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

# The existing city teams represent fictional companies for the demo.
UPDATE_ROUTES = {
    1: ("cluj", "berlin"),
    2: ("berlin", "cluj"),
    3: ("berlin", "new_york"),
    4: ("cluj", "new_york"),
    5: ("berlin", "cluj"),
}

# Earlier demo days are examples; actual recorded days replace these values.
DEMO_OVERTIME = {"2026-12-04": 0, "2026-12-07": 10, "2026-12-08": 20}
DEMO_WORK_MINUTES = {"2026-12-04": 480, "2026-12-07": 490, "2026-12-08": 500}
DEMO_HISTORY_DATES = ("2026-12-04", "2026-12-07", "2026-12-08")
OVERTIME_WARNING_DAYS = 3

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
    digest = [
        item for item in get_digest(now)
        if UPDATE_ROUTES.get(item["id"], (None, None))[1] == g.team.key
    ]
    cities = {team.key: team.city for team in TEAMS}
    acknowledgments = store.handoff_acknowledgments()
    for item in digest:
        item["sender_city"] = cities[UPDATE_ROUTES[item["id"]][0]]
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
    rows = store.overtime_history(g.team.key, report_date.isoformat())
    history = {}
    if report_date.isoformat() == "2026-12-09" and session.get("demo_phase") != "real":
        history = {
            day: {"minutes": minutes, "sample": True}
            for day, minutes in DEMO_OVERTIME.items()
            if day <= report_date.isoformat()
        }
    actual_dates = {row["work_date"] for row in rows}
    for day in actual_dates:
        history[day] = {
            "minutes": sum(row["minutes"] for row in rows if row["work_date"] == day),
            "sample": False,
        }
    streak = 0
    day = report_date
    while history.get(day.isoformat(), {}).get("minutes", 0) > 0:
        streak += 1
        day -= timedelta(days=1)
    overtime_days = [
        {"date": day, **data} for day, data in sorted(history.items(), reverse=True)
    ]

    recorded_minutes = defaultdict(int)
    unavailable_dates = set()
    for row in rows:
        try:
            if not row["clock_out_at"]:
                raise ValueError("Missing clock-out time")
            clock_in = datetime.fromisoformat(row["shift_id"])
            clock_out = datetime.fromisoformat(row["clock_out_at"])
            elapsed = (clock_out - clock_in).total_seconds()
            if elapsed < 0:
                raise ValueError("Clock-out precedes clock-in")
            recorded_minutes[row["work_date"]] += int(elapsed // 60)
        except (ValueError, TypeError):
            unavailable_dates.add(row["work_date"])

    chart_by_date = {}
    if report_date.isoformat() == "2026-12-09" and session.get("demo_phase") != "real":
        for day, count in zip(DEMO_HISTORY_DATES, DEMO_HISTORY.get(g.first_name, ())):
            chart_by_date[day] = {
                "date": day, "tasks": count, "minutes": DEMO_WORK_MINUTES[day],
                "task_sample": True, "time_sample": True,
            }
        today_key = report_date.isoformat()
        chart_by_date[today_key] = {
            "date": today_key, "tasks": len(completed), "minutes": None,
            "task_sample": True, "time_sample": False,
        }
    for day in actual_dates:
        row = chart_by_date.setdefault(day, {
            "date": day, "tasks": None, "minutes": None,
            "task_sample": False, "time_sample": False,
        })
        row["minutes"] = None if day in unavailable_dates else recorded_minutes.get(day)
        row["time_sample"] = False
    chart = [chart_by_date[day] for day in sorted(chart_by_date)[-7:]]
    max_tasks = max((row["tasks"] or 0 for row in chart), default=0)
    max_minutes = max((row["minutes"] or 0 for row in chart), default=0)
    for row in chart:
        row["task_width"] = (
            round(100 * row["tasks"] / max(1, max_tasks))
            if row["tasks"] is not None else 0
        )
        row["time_width"] = (
            round(100 * row["minutes"] / max(1, max_minutes))
            if row["minutes"] is not None else 0
        )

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
        overtime_days=overtime_days,
        streak=streak,
        warning_threshold=OVERTIME_WARNING_DAYS,
        chart=chart,
    )


@bp.post("/acknowledge/<int:update_id>")
def acknowledge(update_id):
    available_ids = {
        item["id"] for item in get_digest(current_moment())
        if UPDATE_ROUTES.get(item["id"], (None, None))[1] == g.team.key
    }
    if update_id not in available_ids:
        abort(404)
    store = _get_store()
    acknowledged = acknowledge_handoff(set(store.handoff_acknowledgments()), update_id)
    if update_id in acknowledged:
        store.acknowledge_update(update_id, g.first_name)
    return redirect(url_for("handoff.index", scenario=session.get("demo_phase")))
