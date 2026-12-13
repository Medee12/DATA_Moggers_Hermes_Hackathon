from collections import defaultdict
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from core.demo import (
    DEMO_NAMES,
    DEMO_ROLES,
    TEAMS,
    country_for_team,
    get_snapshot,
    holiday_for,
    next_working_shift_start,
    non_working_reason,
)
from features.handoff.domain import FACTORY_CASE, Update, acknowledge_handoff, get_digest
from features.messages import _get_store, _is_effective_clocked_off
from features.messages.domain import evaluate_send, format_local_moment, resolve_pending_send

# Completed engineering tasks logged for each teammate on Wednesday, 9 December 2026.
DEMO_COMPLETIONS = (
    Update(
        101,
        "Ana",
        "Shipped idempotency keys for the checkout webhook handler (PR #412).",
        "",
        datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
    ),
    Update(
        102,
        "Ana",
        "Reviewed composite database index migration for billing_events.",
        "",
        datetime(2026, 12, 9, 10, 40, tzinfo=timezone.utc),
    ),
    Update(
        103,
        "Luca",
        "Verified zero-downtime rollout on the EU Kubernetes ingress gateway.",
        "",
        datetime(2026, 12, 9, 11, 0, tzinfo=timezone.utc),
    ),
    Update(
        104,
        "Luca",
        "Tuned Prometheus alert rules to eliminate noisy staging pages.",
        "",
        datetime(2026, 12, 9, 11, 35, tzinfo=timezone.utc),
    ),
    Update(
        105,
        "Sam",
        "Traced /v2/auth/token 502 spike in Datadog back to us-east-1 Redis failover.",
        "",
        datetime(2026, 12, 9, 14, 20, tzinfo=timezone.utc),
    ),
    Update(
        106,
        "Sam",
        "Updated on-call runbook thresholds for synthetic API latency monitors.",
        "",
        datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
    ),
    Update(
        107,
        "Radu",
        "Merged PR #418 virtualizing the team schedule grid for large rosters.",
        "",
        datetime(2026, 12, 9, 9, 15, tzinfo=timezone.utc),
    ),
    Update(
        108,
        "Radu",
        "Fixed keyboard focus handling in the meeting booking drawer.",
        "",
        datetime(2026, 12, 9, 9, 50, tzinfo=timezone.utc),
    ),
    Update(
        109,
        "Nora",
        "Validated Terraform autoscaling plan for the eu-west-1 staging cluster.",
        "",
        datetime(2026, 12, 9, 10, 20, tzinfo=timezone.utc),
    ),
    Update(
        110,
        "Nora",
        "Provisioned isolated preview environment for the v2.4 QA smoke suite.",
        "",
        datetime(2026, 12, 9, 12, 15, tzinfo=timezone.utc),
    ),
    Update(
        111,
        "Daan",
        "Published Figma design system v3.2 alert and empty-state components.",
        "",
        datetime(2026, 12, 9, 10, 10, tzinfo=timezone.utc),
    ),
    Update(
        112,
        "Daan",
        "Audited responsive breakpoints for the daily handoff feed.",
        "",
        datetime(2026, 12, 9, 13, 5, tzinfo=timezone.utc),
    ),
    Update(
        113,
        "Mateo",
        "Repaired nightly dbt incremental model after the event_logs schema update.",
        "",
        datetime(2026, 12, 9, 12, 30, tzinfo=timezone.utc),
    ),
    Update(
        114,
        "Mateo",
        "Benchmarked staging search ranking latency across 50k queries.",
        "",
        datetime(2026, 12, 9, 13, 45, tzinfo=timezone.utc),
    ),
    Update(
        115,
        "Priya",
        "Completed v2.4 dependency CVE sweep and pinned urllib3 to 2.2.3.",
        "",
        datetime(2026, 12, 9, 14, 5, tzinfo=timezone.utc),
    ),
    Update(
        116,
        "Priya",
        "Verified HMAC webhook signature validation across staging endpoints.",
        "",
        datetime(2026, 12, 9, 14, 40, tzinfo=timezone.utc),
    ),
    # Tuesday, 1 Dec 2026 (Romania Great Union Day — non-Romanian offices working normally)
    Update(
        121,
        "Luca",
        "Covered EU backend on-call triage while Cluj-Napoca was off for Great Union Day.",
        "",
        datetime(2026, 12, 1, 10, 15, tzinfo=timezone.utc),
    ),
    Update(
        122,
        "Nora",
        "Executed eu-west-1 Kubernetes patch window with zero downtime.",
        "",
        datetime(2026, 12, 1, 11, 45, tzinfo=timezone.utc),
    ),
    Update(
        123,
        "Sam",
        "Audited Americas failover monitors and updated PagerDuty escalation rules.",
        "",
        datetime(2026, 12, 1, 14, 15, tzinfo=timezone.utc),
    ),
    # Thursday, 26 Nov 2026 (US Thanksgiving — Sam off in NY; EU, BR, and CA working normally)
    Update(
        131,
        "Ana",
        "Ran 3x peak Black Friday load test on payments-api staging cluster.",
        "",
        datetime(2026, 11, 26, 10, 30, tzinfo=timezone.utc),
    ),
    Update(
        132,
        "Priya",
        "Covered North America SRE & security rotation during US Thanksgiving.",
        "",
        datetime(2026, 11, 26, 14, 5, tzinfo=timezone.utc),
    ),
    Update(
        133,
        "Radu",
        "Verified Black Friday promo banner performance and checkout error boundaries.",
        "",
        datetime(2026, 11, 26, 11, 10, tzinfo=timezone.utc),
    ),
)

# Completed-task counts from the previous three workdays for each teammate.
DEMO_HISTORY = {
    "Ana": (2, 1, 2),
    "Luca": (1, 1, 3),
    "Sam": (2, 2, 1),
    "Radu": (2, 3, 2),
    "Nora": (1, 2, 2),
    "Daan": (2, 2, 3),
    "Mateo": (1, 2, 1),
    "Priya": (2, 1, 3),
}

# The existing city teams represent fictional companies for the demo.
UPDATE_ROUTES = {
    1: ("berlin",), 2: ("cluj", "cluj_radu"), 3: ("toronto",),
    4: ("new_york",), 5: ("cluj", "cluj_radu"), 6: ("amsterdam",),
    7: ("berlin",), 8: ("cluj_radu",), 9: ("new_york",), 10: ("dublin",),
    11: ("cluj", "cluj_radu"), 12: ("new_york", "toronto"),
    13: ("new_york",), 14: ("new_york", "cluj", "cluj_radu"),
}

# Earlier demo days are examples; actual recorded days replace these values.
DEMO_OVERTIME = {"2026-12-04": 0, "2026-12-07": 10, "2026-12-08": 20}
DEMO_WORK_MINUTES = {"2026-12-04": 480, "2026-12-07": 490, "2026-12-08": 500}
DEMO_HISTORY_DATES = ("2026-12-04", "2026-12-07", "2026-12-08")
OVERTIME_WARNING_DAYS = 3

bp = Blueprint("handoff", __name__, url_prefix="/handoff", template_folder="templates")


def current_moment():
    return get_snapshot(session.get("demo_phase"), g.clock_team, getattr(g, "demo_date", None))


def _combined_digest(store, now: datetime) -> list[dict]:
    """Merge hardcoded 24h engineering updates with user-sent shared handoffs."""
    window_start = now - timedelta(hours=24)
    items = [item for item in get_digest(now)
             if g.team.key in UPDATE_ROUTES.get(item["id"], ())]
    teams_by_key = {t.key: t for t in TEAMS}
    delivered_ids = {
        msg["id"] for msg in store.list_messages(recipient_key=g.team.key)
        if msg["status"] in ("delivered", "digest")
        and (not msg.get("released_at") or datetime.fromisoformat(msg["released_at"]) <= now)
    }
    for shared in store.list_shared_handoffs():
        outgoing = shared["sender_key"] == g.team.key
        message_id = f"handoff-{shared['id']}-{g.team.key}"
        if not outgoing and (g.team.key not in shared["recipient_keys"] or message_id not in delivered_ids):
            continue
        shared["outgoing"] = outgoing
        if window_start <= shared["timestamp"] <= now:
            labels = []
            for key in shared.get("recipient_keys", []):
                team = teams_by_key.get(key)
                name = DEMO_NAMES.get(key, key.title())
                labels.append(f"{name} · {team.city}" if team else name)
            shared["recipient_labels"] = labels
            items.append(shared)
    items.sort(key=lambda x: x["timestamp"], reverse=True)
    return items


def _recipient_directory(store, now: datetime) -> list[dict]:
    """Build selectable colleagues with local clock, country, and availability."""
    sender_country = country_for_team(g.team)
    directory = []
    for team in TEAMS:
        if team.key == g.team.key:
            continue
        zone = ZoneInfo(team.zone)
        local_dt = now.astimezone(zone)
        is_off = _is_effective_clocked_off(store, team, now)
        holiday_name = holiday_for(team, now)
        off_reason = non_working_reason(team, now)
        if holiday_name:
            status_label = f"Holiday · {holiday_name}"
        elif off_reason:
            status_label = off_reason
        elif is_off:
            status_label = "Off duty"
        else:
            status_label = "On shift"
        next_start = next_working_shift_start(team, now)
        team_country = country_for_team(team) or ""
        directory.append({
            "key": team.key,
            "name": DEMO_NAMES.get(team.key, team.city),
            "role": DEMO_ROLES.get(team.key, ""),
            "city": team.city,
            "country": team_country,
            "is_other_country": bool(team_country and team_country != sender_country),
            "clock": f"{local_dt:%H:%M} {local_dt.tzname()}",
            "is_off": is_off,
            "status_label": status_label,
            "next_window": format_local_moment(next_start, team),
        })
    return directory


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
    digest = _combined_digest(store, now)
    acknowledgments = store.handoff_acknowledgments()
    for item in digest:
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
    completed_items = [
        {
            "fact": task.fact,
            "local_time": task.timestamp_utc.astimezone(zone).strftime("%H:%M %Z"),
            "hour": task.timestamp_utc.astimezone(zone).hour,
        }
        for task in sorted(completed, key=lambda t: t.timestamp_utc)
    ]

    best_hour = None
    comparison = None
    previous = DEMO_HISTORY.get(g.first_name, (2, 1, 2))
    if report_date.isoformat() in ("2026-12-09", "2026-12-01", "2026-11-26"):
        if completed:
            hours = [task.timestamp_utc.astimezone(zone).hour for task in completed]
            most_completed = max(hours.count(hour) for hour in set(hours))
            best_hour = [
                f"{hour:02d}:00–{(hour + 1) % 24:02d}:00"
                for hour in sorted(set(hours)) if hours.count(hour) == most_completed
            ]
        if previous and completed:
            average = sum(previous) / len(previous)
            comparison = {
                "count": len(completed),
                "average": round(average, 1),
                "percent": round((len(completed) - average) / average * 100) if average else None,
            }

    # Diagram 1: 4-day output pace SVG bar chart (Day -3, Day -2, Day -1, Today)
    pace_raw = [
        ("Day -3", previous[0] if len(previous) > 0 else 0, False),
        ("Day -2", previous[1] if len(previous) > 1 else 0, False),
        ("Day -1", previous[2] if len(previous) > 2 else 0, False),
        ("Today", len(completed), True),
    ]
    pace_max = max(max(val for _, val, _ in pace_raw), 3)
    plot_top, plot_bottom = 22, 134
    plot_height = plot_bottom - plot_top
    pace_bars = []
    for idx, (label, val, is_today) in enumerate(pace_raw):
        bar_h = round(val / pace_max * plot_height) if val > 0 else 4
        bar_y = plot_bottom - bar_h
        bar_x = 34 + idx * 78
        pace_bars.append({
            "label": label,
            "count": val,
            "is_today": is_today,
            "x": bar_x,
            "y": bar_y,
            "height": bar_h,
            "center_x": bar_x + 22,
        })
    avg_val = sum(previous) / len(previous) if previous else 0
    avg_y = round(plot_bottom - (avg_val / pace_max * plot_height))
    pace_chart = {
        "bars": pace_bars,
        "average": round(avg_val, 1),
        "avg_y": avg_y,
        "plot_bottom": plot_bottom,
    }

    # Diagram 2: Hourly completion distribution across the local shift (09:00-17:00)
    hour_counts: dict[int, int] = {}
    for item in completed_items:
        hour_counts[item["hour"]] = hour_counts.get(item["hour"], 0) + 1
    max_hour_count = max(hour_counts.values(), default=0)
    hourly_chart = []
    for hr in range(g.team.start_hour, g.team.end_hour):
        cnt = hour_counts.get(hr, 0)
        hourly_chart.append({
            "hour_label": f"{hr:02d}:00",
            "short_label": f"{hr:02d}h",
            "count": cnt,
            "is_peak": max_hour_count > 0 and cnt == max_hour_count,
            "height_pct": round(cnt / max_hour_count * 100) if max_hour_count > 0 else 0,
        })

    # Diagram 3: Off-duty quiet-time protection donut & overtime gauge
    messages = store.list_messages(recipient_key=g.team.key)
    held_count = sum(1 for msg in messages if msg["off_work"] and not msg["urgent"])
    urgent_count = sum(1 for msg in messages if msg["off_work"] and msg["urgent"])
    off_total = held_count + urgent_count
    circumference = 276.46  # 2 * pi * 44
    if off_total > 0:
        held_dash = round(circumference * held_count / off_total, 1)
        urgent_dash = round(circumference * urgent_count / off_total, 1)
        protected_pct = round(held_count / off_total * 100)
    else:
        held_dash = circumference
        urgent_dash = 0.0
        protected_pct = 100
    quiet_chart = {
        "held": held_count,
        "urgent": urgent_count,
        "total": off_total,
        "protected_pct": protected_pct,
        "circumference": circumference,
        "held_dash": held_dash,
        "urgent_dash": urgent_dash,
        "urgent_offset": -held_dash,
    }

    overtime = store.get_overtime(g.team.key, report_date.isoformat())
    overtime_chart = {
        "minutes": overtime,
        "threshold": 30,
        "fill_pct": min(100, round((overtime or 0) / 30 * 100)),
    }

    # Diagram 4: Handoff acknowledgment progress
    ack_count = sum(1 for item in digest if item["acknowledged_by"])
    handoff_summary = {
        "total": len(digest),
        "acknowledged": ack_count,
        "pending": len(digest) - ack_count,
        "pct": round(ack_count / len(digest) * 100) if digest else 0,
        "offices": sorted({item["owner_city"] for item in digest if item.get("owner_city")}),
    }

    handoff_notice = session.pop("handoff_notice", None)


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
        completed_items=completed_items,
        best_hour=best_hour,
        comparison=comparison,
        pace_chart=pace_chart,
        hourly_chart=hourly_chart,
        quiet_chart=quiet_chart,
        overtime_chart=overtime_chart,
        handoff_summary=handoff_summary,
        recipients_directory=_recipient_directory(store, now),
        handoff_notice=handoff_notice,
        holiday_name=holiday_for(g.team, now),
        off_reason=non_working_reason(g.team, now),
        overtime=overtime,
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
        factory_recipients=[team for team in TEAMS if team.city != g.team.city],
        factory_recipient_names=store.get_team_names(),
        countries={team.key: country_for_team(team) for team in TEAMS},
        factory_notice=notice_text,
    )


@bp.post("/send")
def send_handoff():
    now = current_moment()
    zone = ZoneInfo(g.team.zone)
    local_now = now.astimezone(zone)
    report_date = local_now.date()
    if session.get("demo_phase") == "morning":
        report_date -= timedelta(days=1)

    teams_by_key = {t.key: t for t in TEAMS}
    chosen_keys = [
        key for key in request.form.getlist("recipients")
        if key in teams_by_key and key != g.team.key
    ]
    fact = (request.form.get("fact") or "").strip()
    next_action = (request.form.get("next_action") or "").strip()
    include_report = request.form.get("include_report") == "1"

    if not chosen_keys:
        session["handoff_notice"] = {
            "text": "Select at least one colleague to send your handoff and report to.",
            "error": True,
        }
        return redirect(url_for("handoff.index", scenario=session.get("demo_phase")))

    if not fact or not next_action:
        session["handoff_notice"] = {
            "text": "Enter both a handoff summary and the next action for the incoming colleague(s).",
            "error": True,
        }
        return redirect(url_for("handoff.index", scenario=session.get("demo_phase")))

    store = _get_store()
    report_summary = ""
    if include_report:
        completed = [
            task for task in DEMO_COMPLETIONS
            if task.owner == g.first_name
            and task.timestamp_utc.astimezone(zone).date() == report_date
            and task.timestamp_utc <= now
        ]
        report_summary = (
            f"Daily report ({report_date.strftime('%a %d %b')}): "
            f"{len(completed)} task{'' if len(completed) == 1 else 's'} completed."
        )

    shared_id = store.add_shared_handoff(
        sender_key=g.team.key,
        sender_name=g.first_name,
        sender_city=g.team.city,
        recipient_keys=chosen_keys,
        fact=fact,
        next_action=next_action,
        report_summary=report_summary,
        timestamp_utc=now,
    )

    # Also deliver a quiet-time-aware notification to each chosen recipient in Messages.
    store_teams = {t.key: t for t in store.get_team_directory()}
    names_map = store.get_team_names()
    delivery_notes: list[str] = []
    msg_body = f"[Handoff & Report] {fact} Next action: {next_action}"
    if report_summary:
        msg_body = f"{msg_body} ({report_summary})"

    for recipient_key in chosen_keys:
        recipient_team = store_teams.get(recipient_key) or teams_by_key[recipient_key]
        recipient_off = _is_effective_clocked_off(store, recipient_team, now)
        evaluated = evaluate_send(
            g.team.key,
            recipient_key,
            msg_body,
            now,
            f"handoff-{shared_id}-{recipient_key}",
            recipient_clocked_off=recipient_off,
            teams_by_key=store_teams,
            names_by_key=names_map,
        )
        if evaluated["action"] == "deliver_now":
            store.add_message(evaluated["message"])
            delivery_notes.append(f"{DEMO_NAMES[recipient_key]} ({recipient_team.city}: delivered now)")
        else:
            held_msg = resolve_pending_send(evaluated["pending"], is_urgent=False)
            store.add_message(held_msg)
            off_label = non_working_reason(recipient_team, now) or "off duty"
            delivery_notes.append(
                f"{DEMO_NAMES[recipient_key]} ({recipient_team.city}: held until {held_msg['next_window_label']} — {off_label})"
            )

    session["handoff_notice"] = {
        "text": "Handoff & report shared with " + ", ".join(delivery_notes) + ".",
        "error": False,
    }
    return redirect(url_for("handoff.index", scenario=session.get("demo_phase")))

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
    if recipient is None or recipient.city == g.team.city:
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
    store = _get_store()
    available_ids = {item["id"] for item in _combined_digest(store, current_moment()) if not item.get("outgoing")}
    if update_id not in available_ids:
        abort(404)
    acknowledged = acknowledge_handoff(set(store.handoff_acknowledgments()), update_id)
    if update_id in acknowledged:
        store.acknowledge_update(update_id, g.first_name)
    return redirect(url_for("handoff.index", scenario=session.get("demo_phase")))
