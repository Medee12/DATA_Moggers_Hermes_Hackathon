"""Entry point for the Golden Hour hackathon prototype."""

import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Flask, g, redirect, render_template, request, session, url_for

from core.demo import (
    DEFAULT_DEMO_DATE,
    DEMO_DATE_PRESETS,
    DEMO_NAMES,
    DEMO_ROLES,
    SCENARIOS,
    TEAMS,
    get_snapshot,
    holidays_by_iso_date,
    make_overview,
    parse_demo_date,
)
from features.handoff import bp as handoff
from features.messages import bp as messages, _get_store
from features.planner import bp as planner
from features.planner.calendar_db import reset_db as reset_planner_calendars
from features.shifts import bp as shifts

app = Flask(__name__)
# Feature modules keep local demo actions in a signed browser session.
# Restarting the local server resets these demo sessions.
app.secret_key = secrets.token_hex(32)
for feature in (shifts, planner, messages, handoff):
    app.register_blueprint(feature)

NAV = (
    ("Overview", "overview"),
    ("Team planner", "planner.index"),
    ("My shift", "shifts.index"),
    ("Relay", "messages.index"),
    ("Handoff & report", "handoff.index"),
)


def selected_scenario():
    key = session.get("demo_phase", "overlap")
    return key if key in SCENARIOS else "overlap"


def selected_demo_date() -> str:
    return parse_demo_date(session.get("demo_date")).isoformat()


def _build_brand_pulse() -> dict[str, object]:
    """Compute a lightweight 5-timezone pulse shown when hovering the Golden Hour logo."""
    active_team = getattr(g, "team", None) or TEAMS[0]
    clock_team = getattr(g, "clock_team", None) or active_team
    now = get_snapshot(selected_scenario(), clock_team, getattr(g, "demo_date", None))
    overview_data = make_overview(now, active_team)
    seen_zones: set[str] = set()
    hubs: list[dict[str, object]] = []
    for row in overview_data["rows"]:
        key = row["city"]
        if row["zone"] in seen_zones and key not in ("Cluj-Napoca", "New York"):
            continue
        if any(h["city"] == key for h in hubs):
            continue
        seen_zones.add(row["zone"])
        hubs.append({
            "city": row["city"],
            "clock": row["clock"],
            "zone": row["zone"],
            "on_shift": row["on_shift"],
            "off_reason": row["off_reason"],
        })
    return {
        "date": overview_data["date"],
        "overlap_label": overview_data["overlap_label"],
        "in_overlap": overview_data["in_overlap"],
        "holiday_names": overview_data["holiday_names"],
        "hubs": hubs[:5],
    }


@app.context_processor
def shared_ui():
    return {
        "nav": NAV,
        "scenario": selected_scenario(),
        "scenarios": SCENARIOS,
        "demo_date_iso": selected_demo_date(),
        "demo_date_presets": DEMO_DATE_PRESETS,
        "public_holidays_map": holidays_by_iso_date(),
        "brand_pulse": _build_brand_pulse() if getattr(g, "team", None) else None,
    }


@app.before_request
def load_demo_account():
    key = session.get("account")
    g.team = next((team for team in TEAMS if team.key == key), None)
    g.first_name = DEMO_NAMES.get(key)
    requested_date = request.args.get("date")
    if requested_date is not None and requested_date.strip():
        session["demo_date"] = parse_demo_date(requested_date).isoformat()
    requested = request.args.get("scenario")
    if requested is not None:
        selected = requested if requested in SCENARIOS else "overlap"
        if selected == "holiday_ro" and not requested_date:
            session["demo_date"] = "2026-12-01"
        elif selected != "holiday_ro" and session.get("demo_phase") == "holiday_ro" and not requested_date:
            session["demo_date"] = DEFAULT_DEMO_DATE.isoformat()
        if g.team and (selected != session.get("demo_phase") or request.args.get("select_time") == "1"):
            session["demo_anchor"] = g.team.key
        session["demo_phase"] = selected
    g.demo_date = parse_demo_date(session.get("demo_date"))
    anchor = session.get("demo_anchor")
    g.clock_team = next((team for team in TEAMS if team.key == anchor), g.team)
    if g.team is None and request.endpoint not in (None, "login", "static"):
        return redirect(url_for("login", scenario=selected_scenario()))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        key = request.form.get("account", "")
        if key not in DEMO_NAMES:
            return render_template("login.html", teams=TEAMS, names=DEMO_NAMES, roles=DEMO_ROLES,
                                   error="Choose one of the team accounts."), 400
        phase = selected_scenario()
        saved_date = selected_demo_date()
        anchor = session.get("demo_anchor") or key
        session.clear()
        session["account"] = key
        session["demo_anchor"] = anchor
        session["demo_phase"] = phase
        session["demo_date"] = saved_date
        return redirect(url_for("overview", scenario=selected_scenario()))
    return render_template("login.html", teams=TEAMS, names=DEMO_NAMES, roles=DEMO_ROLES)


@app.post("/demo/reset")
def reset_demo():
    reset_planner_calendars(app.config.get("PLANNER_DB_PATH"))
    store = _get_store()
    store.reset_messages()
    store.reset_report()
    account = session.get("account")
    session.clear()
    session["account"] = account
    session["demo_anchor"] = account
    session["demo_phase"] = "planning"
    session["demo_date"] = DEFAULT_DEMO_DATE.isoformat()
    return redirect(url_for("overview"))


@app.post("/logout")
def logout():
    phase = selected_scenario()
    saved_date = selected_demo_date()
    anchor = session.get("demo_anchor")
    session.clear()
    session["demo_phase"] = phase
    session["demo_date"] = saved_date
    if anchor:
        session["demo_anchor"] = anchor
    return redirect(url_for("login", scenario=phase))


@app.get("/")
def overview():
    now = get_snapshot(selected_scenario(), g.clock_team, g.demo_date)
    live_time = datetime.now(timezone.utc).astimezone(ZoneInfo(g.team.zone))
    return render_template("overview.html", view=make_overview(now, g.team),
                           live_time=live_time.strftime("%H:%M:%S"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
