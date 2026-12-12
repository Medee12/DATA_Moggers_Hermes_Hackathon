"""Entry point for the Golden Hour hackathon prototype."""

import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Flask, g, redirect, render_template, request, session, url_for

from core.demo import SCENARIOS, TEAMS, get_snapshot, make_overview
from features.handoff import bp as handoff
from features.messages import bp as messages, _get_store
from features.planner import bp as planner
from features.planner.calendar_db import reset_db as reset_planner_calendars
from features.shifts import bp as shifts

app = Flask(__name__)
# Feature teams can keep fictional demo actions in a signed browser session.
# Restarting the local server resets these demo sessions.
app.secret_key = secrets.token_hex(32)
for feature in (shifts, planner, messages, handoff):
    app.register_blueprint(feature)

NAV = (
    ("Overview", "overview"),
    ("Team planner", "planner.index"),
    ("My shift", "shifts.index"),
    ("Messages", "messages.index"),
    ("Handoff", "handoff.index"),
)

# One fictional account per demo team. The session keeps only the team key.
DEMO_NAMES = {"cluj": "Ana", "berlin": "Luca", "new_york": "Sam"}


def selected_scenario():
    key = session.get("demo_phase", "overlap")
    return key if key in SCENARIOS else "overlap"


@app.context_processor
def shared_ui():
    return {"nav": NAV, "scenario": selected_scenario(), "scenarios": SCENARIOS}


@app.before_request
def load_demo_account():
    requested = request.args.get("scenario")
    if requested is not None:
        session["demo_phase"] = requested if requested in SCENARIOS else "overlap"
    key = session.get("account")
    g.team = next((team for team in TEAMS if team.key == key), None)
    g.first_name = DEMO_NAMES.get(key)
    if g.team is None and request.endpoint not in (None, "login", "static"):
        return redirect(url_for("login", scenario=selected_scenario()))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        key = request.form.get("account", "")
        if key not in DEMO_NAMES:
            return render_template("login.html", teams=TEAMS, names=DEMO_NAMES,
                                   error="Choose one of the three demo accounts."), 400
        phase = selected_scenario()
        session.clear()
        session["account"] = key
        session["demo_phase"] = phase
        return redirect(url_for("overview", scenario=selected_scenario()))
    return render_template("login.html", teams=TEAMS, names=DEMO_NAMES)


@app.post("/demo/reset")
def reset_demo():
    reset_planner_calendars(app.config.get("PLANNER_DB_PATH"))
    _get_store().reset_messages()
    account = session.get("account")
    session.clear()
    session["account"] = account
    session["demo_phase"] = "planning"
    return redirect(url_for("overview"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login", scenario=selected_scenario()))


@app.get("/")
def overview():
    now = get_snapshot(selected_scenario())
    real_now = datetime.now(timezone.utc)
    live_clocks = [
        {"city": team.city, "zone": team.zone,
         "time": real_now.astimezone(ZoneInfo(team.zone)).strftime("%H:%M:%S")}
        for team in TEAMS
    ]
    return render_template("overview.html", view=make_overview(now, g.team),
                           live_clocks=live_clocks)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
