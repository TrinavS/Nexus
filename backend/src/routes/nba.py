"""Next-best-action API: what to do about a contact, the follow-up draft, and approve / reject / edit."""
from flask import Blueprint, abort, current_app, request
from ..auth import user_name

from .. import nba
from ..db import get_db

nba_bp = Blueprint("nba", __name__, url_prefix="/api/nba")


def _user():
    return user_name()


def _body():
    return request.get_json(silent=True) or {}


@nba_bp.errorhandler(nba.NbaError)
def _nba_error(e):
    return {"error": str(e), **e.detail}, e.status


@nba_bp.get("/queue")
def queue():
    """Open leads that need a follow-up, most neglected first."""
    return {"leads": nba.queue(get_db())}


@nba_bp.get("/contacts/<int:contact_id>")
def contact_history(contact_id):
    """Every recommendation made for a contact and the drafts filed on them."""
    if get_db().execute("SELECT 1 FROM contacts WHERE id = ?", (contact_id,)).fetchone() is None:
        abort(404, "Contact not found")
    return nba.history(get_db(), contact_id)


@nba_bp.post("/contacts/<int:contact_id>/recommendation")
def recommend(contact_id):
    """The current recommendation for the contact (made if there isn't a pending one). Only reads records and stores the suggestion."""
    return {"recommendation": nba.evaluate(get_db(), contact_id, _user())}


@nba_bp.get("/recommendations/<int:rec_id>")
def show(rec_id):
    db = get_db()
    return {**nba.serialize(db, nba.get(db, rec_id)), "versions": nba.versions(db, rec_id)}


@nba_bp.post("/recommendations/<int:rec_id>/draft")
def draft(rec_id):
    """Write the email draft, or write it again (optionally with an instruction such as 'shorter'). Never sends anything."""
    return nba.write_draft(get_db(), rec_id, _user(), _body().get("instruction", ""))


@nba_bp.patch("/recommendations/<int:rec_id>")
def edit(rec_id):
    return nba.edit(get_db(), rec_id, _body(), _user())


@nba_bp.post("/recommendations/<int:rec_id>/approve")
def approve(rec_id):
    return nba.approve(get_db(), rec_id, _user(), bool(_body().get("acknowledgeWarnings")))


@nba_bp.post("/recommendations/<int:rec_id>/reject")
def reject(rec_id):
    return nba.reject(get_db(), rec_id, _body().get("note", ""), _user())
