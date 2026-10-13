from flask import Blueprint, g, request

from .. import search
from ..db import get_db

search_bp = Blueprint("search", __name__, url_prefix="/api/search")


@search_bp.get("/")
def global_search():
    """Results from every area the signed-in person's role may read; the rest is never queried."""
    return search.search(get_db(), request.args.get("q", ""), g.user["permissions"])
