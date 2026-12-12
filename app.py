"""Entry point for the Golden Hour hackathon prototype."""

import secrets

from flask import Flask, g, redirect, render_template, request, session, url_for

from core.demo import SCENARIOS, TEAMS, get_snapshot, make_overview
from features.handoff import bp as handoff
from features.messages import bp as messages
from features.planner import bp as planner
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
    key = request.args.get("scenario", "overlap")
    return key if key in SCENARIOS else "overlap"


@app.context_processor
def shared_ui():
    return {"nav": NAV, "scenario": selected_scenario(), "scenarios": SCENARIOS}


@app.before_request
def load_demo_account():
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
        session.clear()
        session["account"] = key
        return redirect(url_for("overview", scenario=selected_scenario()))
    return render_template("login.html", teams=TEAMS, names=DEMO_NAMES)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login", scenario=selected_scenario()))


@app.get("/")
def overview():
    now = get_snapshot(selected_scenario())
    return render_template("overview.html", view=make_overview(now, g.team))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
