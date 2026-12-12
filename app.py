"""Entry point for the Golden Hour hackathon prototype."""

import secrets

from flask import Flask, render_template, request

from core.demo import SCENARIOS, get_snapshot, make_overview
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
    ("Shifts", "shifts.index"),
    ("Golden hour", "planner.index"),
    ("Messages", "messages.index"),
    ("Handoff", "handoff.index"),
)


def selected_scenario():
    key = request.args.get("scenario", "overlap")
    return key if key in SCENARIOS else "overlap"


@app.context_processor
def shared_ui():
    return {"nav": NAV, "scenario": selected_scenario(), "scenarios": SCENARIOS}


@app.get("/")
def overview():
    now = get_snapshot(selected_scenario())
    return render_template("overview.html", view=make_overview(now))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
