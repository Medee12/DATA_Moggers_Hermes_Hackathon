from flask import Blueprint, render_template, request

from core.demo import HOME, get_snapshot, local_shift

bp = Blueprint("shifts", __name__, url_prefix="/shifts", template_folder="templates")


@bp.get("", strict_slashes=False)
def index():
    now = get_snapshot(request.args.get("scenario"))
    start, end = local_shift(HOME, now)
    remaining = int((end - now).total_seconds() // 60)
    return render_template("shifts/index.html", start=start, end=end, remaining=remaining)
