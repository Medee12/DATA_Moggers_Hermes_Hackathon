from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from uuid import uuid4

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from core.demo import TEAMS, get_snapshot
from features.handoff.domain import FACTORY_CASE, Update, acknowledge_handoff, get_digest
from features.messages import _get_store, _is_effective_clocked_off
from features.messages.domain import evaluate_send, resolve_pending_send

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


def current_report_date(now):
    day = now.astimezone(ZoneInfo(g.team.zone)).date()
    return day - timedelta(days=1) if session.get("demo_phase") == "morning" else day


def final_report_moment(store, report_date, now, rows):
    """A report is final only after this day's shift has actually been closed."""
    active = store.get_active_shift(g.team.key)
    if active and datetime.fromisoformat(active).astimezone(ZoneInfo(g.team.zone)).date() == report_date:
        return None
    day_rows = [row for row in rows if row["work_date"] == report_date.isoformat()]
    if not day_rows or any(not row["clock_out_at"] for row in day_rows):
        return None
    closed_at = max(datetime.fromisoformat(row["clock_out_at"]) for row in day_rows)
    return closed_at if closed_at <= now else None


def completed_work(report_date, through_moment):
    return [
        task for task in DEMO_COMPLETIONS
        if task.owner == g.first_name
        and task.timestamp_utc.astimezone(ZoneInfo(g.team.zone)).date() == report_date
        and task.timestamp_utc <= through_moment
    ]


def visible_factory_handoffs(store, now):
    """Keep queued reports with the sender until Messages releases them."""
    cities = {team.key: team.city for team in TEAMS}
    visible = []
    for item in store.factory_handoffs(g.team.key):
        if datetime.fromisoformat(item["sent_at"]) > now:
            continue
        if item["report"]["case"]["title"] == "Factory Test · Case 042":
            item["report"]["case"]["title"] = FACTORY_CASE["title"]
        item["outgoing"] = item["sender_key"] == g.team.key
        if not item["outgoing"] and item["status"] == "held":
            continue
        item["sender_city"] = cities[item["sender_key"]]
        item["recipient_city"] = cities[item["recipient_key"]]
        item["local_time"] = datetime.fromisoformat(item["sent_at"]).astimezone(ZoneInfo(g.team.zone))
        if item["acknowledged_at"] and datetime.fromisoformat(item["acknowledged_at"]) > now:
            item["acknowledged_by"] = None
        visible.append(item)
    return visible


@bp.get("", strict_slashes=False)
def index():
    now = current_moment()
    zone = ZoneInfo(g.team.zone)
    local_now = now.astimezone(zone)
    report_date = current_report_date(now)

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

    rows = store.overtime_history(g.team.key, report_date.isoformat())
    final_at = final_report_moment(store, report_date, now, rows)
    completed = completed_work(report_date, final_at or now)
    if final_at:
        session["factory_report_seen"] = {"date": report_date.isoformat(), "closed_at": final_at.isoformat()}
    else:
        session.pop("factory_report_seen", None)
    transfers = visible_factory_handoffs(store, now)
    already_sent = any(item["outgoing"] and item["report_date"] == report_date.isoformat() for item in transfers)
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
    notice = session.pop("factory_notice", None)
    notice_text = notice["text"] if notice and datetime.fromisoformat(notice["at"]) <= now else None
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
        final_report=final_at is not None,
        factory_case=FACTORY_CASE,
        factory_handoffs=transfers,
        factory_already_sent=already_sent,
        factory_recipients=[team for team in TEAMS if team.key != g.team.key],
        factory_recipient_names=store.get_team_names(),
        factory_notice=notice_text,
    )


@bp.post("/factory/send")
def send_factory():
    now = current_moment()
    report_date = current_report_date(now)
    store = _get_store()
    rows = store.overtime_history(g.team.key, report_date.isoformat())
    final_at = final_report_moment(store, report_date, now, rows)
    expected_review = {"date": report_date.isoformat(), "closed_at": final_at.isoformat()} if final_at else None
    if not final_at or session.get("factory_report_seen") != expected_review:
        abort(400, description="Clock out and open your final daily report before sending a handoff.")
    if request.form.get("report_date") != report_date.isoformat():
        abort(400, description="The report date changed. Reopen Handoff & report before sending.")
    recipient = next((team for team in TEAMS if team.key == request.form.get("recipient")), None)
    if recipient is None or recipient.key == g.team.key:
        abort(400, description="Choose a company in another city.")

    # Snapshot only the shared work content. Personal overtime never leaves this report.
    tasks = [task.fact for task in completed_work(report_date, final_at)]
    report = {"date": report_date.isoformat(), "tasks": tasks, "case": FACTORY_CASE}
    body = "\n".join([
        FACTORY_CASE["title"], f"Work report for {report_date.isoformat()}",
        "Completed tasks: " + ("; ".join(tasks) if tasks else "No completed tasks recorded for this day."),
        "Incident: " + FACTORY_CASE["incident"], "Cause: " + FACTORY_CASE["cause"],
        "Next action: " + FACTORY_CASE["next_action"], "Responsibility: " + FACTORY_CASE["responsibility"],
        "Open Handoff & report to acknowledge receipt.",
    ])
    evaluated = evaluate_send(
        g.team.key, recipient.key, body, now, uuid4().hex,
        recipient_clocked_off=_is_effective_clocked_off(store, recipient, now),
    )
    msg = (evaluated["message"] if evaluated["action"] == "deliver_now"
           else resolve_pending_send(evaluated["pending"], is_urgent=False))
    sent = store.send_factory_handoff(msg, report, now.isoformat())
    if not sent:
        notice = "This day's handoff was already sent. No duplicate was created."
    elif msg["status"] == "held":
        notice = f"Handoff queued for {recipient.city}. It will arrive when the recipient clocks in."
    else:
        notice = f"Handoff sent to {recipient.city}. Awaiting acknowledgment."
    session["factory_notice"] = {"text": notice, "at": now.isoformat()}
    return redirect(url_for("handoff.index", scenario=session.get("demo_phase"), _anchor="factory-test"))


@bp.post("/factory/<handoff_id>/acknowledge")
def acknowledge_factory(handoff_id):
    now = current_moment()
    if not _get_store().acknowledge_factory_handoff(
        handoff_id, g.team.key, g.first_name, now.isoformat(),
    ):
        abort(404)
    session["factory_notice"] = {
        "text": "Receipt confirmed. The sending company can now see your acknowledgment.",
        "at": now.isoformat(),
    }
    return redirect(url_for("handoff.index", scenario=session.get("demo_phase"), _anchor="factory-test"))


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
