from zoneinfo import ZoneInfo

from flask import Blueprint, render_template, request

from core.demo import TEAMS, get_snapshot, local_shift, shared_window

bp = Blueprint("planner", __name__, url_prefix="/planner", template_folder="templates")


@bp.get("", strict_slashes=False)
def index():
    now = get_snapshot(request.args.get("scenario"))
    windows = [local_shift(team, now) for team in TEAMS]
    overlap = shared_window(windows)
    slots = []
    if overlap:
        start, end = overlap
        for team in TEAMS:
            zone = ZoneInfo(team.zone)
            slots.append((team.city, start.astimezone(zone), end.astimezone(zone)))
    return render_template("planner/index.html", slots=slots)
