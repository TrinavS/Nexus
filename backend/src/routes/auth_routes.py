"""Access roles: the catalogue, and giving someone a role."""
from flask import Blueprint, abort, current_app, request

from .. import audit, rbac
from ..auth import DEMO_ACCOUNTS, AuthError, current, demo_account, ensure_demo_person, issue_demo_token, user_name
from ..db import get_db

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.get("/roles")
def roles():
    """Every role, what it is for, and the permissions it holds (the Team page shows these)."""
    return {
        "roles": [{"key": k, "label": r["label"], "about": r["about"], "rank": r["rank"], "assignable": k in rbac.ASSIGNABLE,
                   "permissions": sorted(r["perms"])} for k, r in sorted(rbac.ROLES.items(), key=lambda kv: -kv[1]["rank"])],
        "permissions": rbac.PERMISSIONS,
    }


@auth_bp.get("/demo-accounts")
def demo_accounts():
    """The accounts the sign-in page offers. Empty unless DEMO_LOGIN=1."""
    on = bool(current_app.config.get("DEMO_LOGIN"))
    return {"enabled": on, "accounts": [{k: a[k] for k in ("key", "name", "email", "title", "about")} | {"role": rbac.ROLES[a["role"]]["label"], "roleKey": a["role"]}
                                       for a in DEMO_ACCOUNTS] if on else []}


@auth_bp.post("/demo-login")
def demo_login():
    """Sign in as one of the demo accounts, with no password. Only exists when DEMO_LOGIN=1."""
    if not current_app.config.get("DEMO_LOGIN"):
        abort(404, "Demo accounts are not enabled.")
    account = demo_account(str((request.get_json(silent=True) or {}).get("account") or ""))
    if account is None:
        abort(400, "Choose one of the demo accounts.")
    db = get_db()
    try:
        row = ensure_demo_person(db, account)
    except AuthError as e:
        abort(e.status, str(e))
    audit.log(db, row["name"], "Access", "Demo sign-in", row["name"], "Success", f"Signed in with the demo account ({rbac.ROLES[row['role_key']]['label']})", "users", None, "action")
    return {"token": issue_demo_token(current_app.config, account), "expiresInHours": current_app.config["DEMO_LOGIN_HOURS"]}


@auth_bp.put("/members/<int:member_id>/role")
def set_role(member_id):
    """Give a person an access role. You can't change your own, can't touch someone at or above your level (owners excepted),
    can only hand out roles below yours, and the workspace can never be left without an active owner."""
    new = str((request.get_json(silent=True) or {}).get("role") or "")
    if new not in rbac.ASSIGNABLE:
        abort(400, f"Choose one of: {', '.join(rbac.ASSIGNABLE)}.")
    db, me = get_db(), current()
    row = db.execute("SELECT * FROM team_members WHERE id = ?", (member_id,)).fetchone()
    if row is None:
        abort(404, "Person not found")
    if me["id"] == member_id:
        abort(403, "You can't change your own role. Ask another admin.")
    mine = me["roleKey"]
    if mine != "owner":
        if rbac.rank(row["role_key"]) >= rbac.rank(mine):
            abort(403, f"You can't change the role of someone who is {rbac.ROLES[row['role_key']]['label']}.")
        if rbac.rank(new) >= rbac.rank(mine):
            abort(403, f"You can only give roles below your own ({rbac.ROLES[mine]['label']}).")
    if row["role_key"] == "owner" and new != "owner":
        others = db.execute("SELECT COUNT(*) FROM team_members WHERE role_key = 'owner' AND active = 1 AND id != ?", (member_id,)).fetchone()[0]
        if not others:
            abort(409, "That would leave the workspace without an owner. Make someone else an owner first.")
    if row["role_key"] == new:
        return {"member": _member(row)}
    db.execute("UPDATE team_members SET role_key = ? WHERE id = ?", (new, member_id))
    db.commit()
    audit.log(db, user_name(), "Access", "Access role changed", row["name"], "Success",
              f"{rbac.ROLES[row['role_key']]['label']} -> {rbac.ROLES[new]['label']}", "users", None, "action")
    return {"member": _member(db.execute("SELECT * FROM team_members WHERE id = ?", (member_id,)).fetchone())}


def _member(r):
    return {"id": r["id"], "name": r["name"], "email": r["email"], "roleKey": r["role_key"], "role": rbac.ROLES[r["role_key"]]["label"],
            "signedUp": bool(r["auth_user_id"])}
