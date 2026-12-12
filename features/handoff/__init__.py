from flask import Blueprint, render_template

bp = Blueprint("handoff", __name__, url_prefix="/handoff", template_folder="templates")


@bp.get("", strict_slashes=False)
def index():
    return render_template("handoff/index.html")
