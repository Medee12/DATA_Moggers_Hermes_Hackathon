from flask import Blueprint, g, render_template, session
from zoneinfo import ZoneInfo

from core.demo import get_snapshot

bp = Blueprint("handoff", __name__, url_prefix="/handoff", template_folder="templates")


@bp.get("", strict_slashes=False)
def index():
    now = get_snapshot(session.get("demo_phase"), g.clock_team).astimezone(ZoneInfo(g.team.zone))
    return render_template("handoff/index.html", demo_now=now)
