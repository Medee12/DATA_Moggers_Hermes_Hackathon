from flask import Blueprint, g, render_template, session

from core.demo import get_snapshot, local_shift

bp = Blueprint("shifts", __name__, url_prefix="/shifts", template_folder="templates")


@bp.get("", strict_slashes=False)
def index():
    now = get_snapshot(session.get("demo_phase"))
    start, end = local_shift(g.team, now)
    remaining = int((end - now).total_seconds() // 60)
    return render_template("shifts/index.html", start=start, end=end, remaining=remaining)
