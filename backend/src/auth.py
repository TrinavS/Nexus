"""Who is calling, and may they?

Sign-in is Supabase Auth. The browser signs in with supabase-js and sends its access token (a JWT) as `Authorization: Bearer ...`.
The backend only verifies that token against the project's public signing keys (JWKS); it never sees a password. The verified
token is matched to a person in `team_members` (by Supabase user id, or by verified email the first time), and that person's
role decides what they may do (see rbac.py). One `before_request` hook applies this to every `/api/*` route.

With `AUTH_REQUIRED=0` nothing is checked and everyone acts as CURRENT_USER with the Owner role: the old single-user demo mode.
"""
import hashlib
import hmac
import json
import re
import threading
import time
import urllib.request

import jwt
from flask import current_app, g, has_request_context, jsonify, request

from . import audit, rbac
from .db import get_db
from .timefmt import now_iso

_jwks_cache = {"at": 0.0, "keys": None}
_people = {}                 # token subject -> (expires, person): saves a database round trip on every request
PEOPLE_TTL = 15
_lock = threading.Lock()
JWKS_TTL = 3600


class AuthError(Exception):
    def __init__(self, message, status=401):
        super().__init__(message)
        self.status = status


# --- demo accounts -------------------------------------------------------------------------------

DEMO_ISSUER = "nexus-demo"
DEMO_ACCOUNTS = [
    {"key": "sarah", "name": "Sarah Chen", "email": "sarah@nexus.local", "role": "owner", "title": "Workspace owner",
     "about": "Everything, including billing and who the other owners are."},
    {"key": "maya", "name": "Maya Patel", "email": "maya@nexus.local", "role": "manager", "title": "Operations manager",
     "about": "Approves AI actions, launches campaigns, manages workflows."},
    {"key": "james", "name": "James Wilson", "email": "james@nexus.local", "role": "member", "title": "Sales",
     "about": "Does the day-to-day work and starts AI tasks, but can't approve them."},
    {"key": "ava", "name": "Ava Thompson", "email": "ava@nexus.local", "role": "viewer", "title": "Fulfilment",
     "about": "Read-only: can look around but not change anything."},
]


def demo_account(key):
    return next((a for a in DEMO_ACCOUNTS if a["key"] == key), None)


def _demo_secret(config):
    """Derived from SECRET_KEY, so it is never the raw secret, and only ever used for demo tokens."""
    return hmac.new(str(config["SECRET_KEY"]).encode(), b"nexus-demo-login", hashlib.sha256).digest()


def issue_demo_token(config, account):
    now = int(time.time())
    return jwt.encode({"iss": DEMO_ISSUER, "sub": "demo:" + account["key"], "aud": "authenticated", "iat": now,
                       "exp": now + config["DEMO_LOGIN_HOURS"] * 3600}, _demo_secret(config), algorithm="HS256")


def ensure_demo_person(db, account):
    """The team member behind a demo account, linked to it. A role set by a person later is left alone."""
    sub = "demo:" + account["key"]
    row = db.execute("SELECT * FROM team_members WHERE auth_user_id = ?", (sub,)).fetchone()
    if row is not None:
        return row
    row = db.execute("SELECT * FROM team_members WHERE name = ? COLLATE NOCASE", (account["name"],)).fetchone()
    if row is not None and row["auth_user_id"]:
        raise AuthError(f"{account['name']} is already a real sign-in, so that demo account is not available.", 409)
    if row is None:
        db.execute("INSERT INTO team_members (name, email, role, role_key, auth_user_id, created_at) VALUES (?,?,?,?,?,?)",
                   (account["name"], account["email"], account["title"], account["role"], sub, now_iso()))
    else:
        db.execute("UPDATE team_members SET auth_user_id = ?, role_key = CASE WHEN role_key = 'member' THEN ? ELSE role_key END, email = CASE WHEN email = '' THEN ? ELSE email END WHERE id = ?",
                   (sub, account["role"], account["email"], row["id"]))
    db.commit()
    return db.execute("SELECT * FROM team_members WHERE auth_user_id = ?", (sub,)).fetchone()


def _verify_demo_token(token, config):
    if not config.get("DEMO_LOGIN"):
        raise AuthError("Your session is not valid. Sign in again.")
    try:
        return jwt.decode(token, _demo_secret(config), algorithms=["HS256"], audience="authenticated", issuer=DEMO_ISSUER,
                          options={"require": ["exp", "sub", "iss"]})
    except jwt.ExpiredSignatureError:
        raise AuthError("Your session expired. Sign in again.") from None
    except jwt.PyJWTError:
        raise AuthError("Your session is not valid. Sign in again.") from None


# --- tokens --------------------------------------------------------------------------------------

def supabase_url(config):
    """The project URL: SUPABASE_URL, or worked out from a Supabase DATABASE_URL (the user is `postgres.<project ref>`)."""
    if config.get("SUPABASE_URL"):
        return config["SUPABASE_URL"].rstrip("/")
    m = re.search(r"//postgres\.([a-z0-9]+):", config.get("DATABASE_URL", "") or "")
    return f"https://{m.group(1)}.supabase.co" if m else ""


def _jwks(config):
    if config.get("AUTH_JWKS"):                   # injected by tests
        return config["AUTH_JWKS"]
    base = supabase_url(config)
    if not base:
        raise AuthError("Sign-in is not configured: set SUPABASE_URL.", 503)
    with _lock:
        if _jwks_cache["keys"] is None or time.time() - _jwks_cache["at"] > JWKS_TTL:
            try:
                with urllib.request.urlopen(f"{base}/auth/v1/.well-known/jwks.json", timeout=10) as res:
                    _jwks_cache.update(keys=json.loads(res.read()), at=time.time())
            except Exception:
                if _jwks_cache["keys"] is None:
                    raise AuthError("Could not reach the sign-in service to check your session.", 503) from None
        return _jwks_cache["keys"]


def verify_token(token, config):
    """The token's claims, or AuthError. Accepts only asymmetric signatures from the project's published keys."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise AuthError("Your session is not valid. Sign in again.") from None
    if header.get("alg") == "HS256":                      # the only symmetric tokens ever accepted are Nexus's own demo ones
        return _verify_demo_token(token, config)
    if header.get("alg") not in ("ES256", "RS256"):
        raise AuthError("Your session is not valid. Sign in again.")
    keys = _jwks(config).get("keys", [])
    key = next((k for k in keys if k.get("kid") == header.get("kid")), None)
    if key is None:
        with _lock:
            _jwks_cache["keys"] = None                  # a rotated key: look again once
        key = next((k for k in _jwks(config).get("keys", []) if k.get("kid") == header.get("kid")), None)
    if key is None:
        raise AuthError("Your session is not valid. Sign in again.")
    base = supabase_url(config)
    try:
        return jwt.decode(token, jwt.PyJWK(key).key, algorithms=[header["alg"]], audience=config.get("AUTH_AUDIENCE", "authenticated"),
                          issuer=f"{base}/auth/v1" if base and not config.get("AUTH_JWKS") else None,
                          options={"require": ["exp", "sub"], "verify_iss": bool(base and not config.get("AUTH_JWKS"))})
    except jwt.ExpiredSignatureError:
        raise AuthError("Your session expired. Sign in again.") from None
    except jwt.PyJWTError:
        raise AuthError("Your session is not valid. Sign in again.") from None


# --- people --------------------------------------------------------------------------------------

def _person(row, claims=None):
    perms = rbac.permissions_of(row["role_key"])
    return {"id": row["id"], "name": row["name"], "email": row["email"], "roleKey": row["role_key"], "role": rbac.ROLES[row["role_key"]]["label"],
            "permissions": perms, "active": bool(row["active"]), "demo": str(row["auth_user_id"]).startswith("demo:")}


def _unique_name(db, wanted):
    wanted = " ".join(wanted.split())[:100] or "New user"
    name, n = wanted, 1
    while db.execute("SELECT 1 FROM team_members WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
        n += 1
        name = f"{wanted} ({n})"
    return name


def resolve_person(db, claims, config):
    """The team member for a verified token, linking or creating one the first time this account is seen."""
    sub = claims["sub"]
    meta = claims.get("user_metadata") or {}
    email = str(claims.get("email") or "").strip().lower()
    verified = bool(meta.get("email_verified")) or bool(config.get("AUTH_TRUST_UNVERIFIED_EMAIL"))
    row = db.execute("SELECT * FROM team_members WHERE auth_user_id = ?", (sub,)).fetchone()
    if row is None:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute("SELECT * FROM team_members WHERE auth_user_id = ?", (sub,)).fetchone()
            if row is None and email and verified:       # someone added them by email before they signed up
                row = db.execute("SELECT * FROM team_members WHERE email = ? COLLATE NOCASE AND auth_user_id = '' ORDER BY id LIMIT 1", (email,)).fetchone()
                if row is not None:
                    db.execute("UPDATE team_members SET auth_user_id = ? WHERE id = ?", (sub, row["id"]))
                    audit.log(db, row["name"], "Access", "Account linked", row["name"], "Success", f"Signed in for the first time as {email}", "users", None, "action")
            if row is None:
                locked_to = str(config.get("AUTH_BOOTSTRAP_EMAIL") or "").strip().lower()
                has_owner = db.execute("SELECT 1 FROM team_members WHERE role_key = 'owner' AND auth_user_id != '' AND auth_user_id NOT LIKE 'demo:%' AND active = 1").fetchone()
                first = verified and not has_owner and (not locked_to or email == locked_to)
                role = "owner" if first else "pending"
                name = _unique_name(db, meta.get("full_name") or meta.get("name") or (email.split("@")[0] if email else "New user"))
                db.execute("INSERT INTO team_members (name, email, role, role_key, auth_user_id, active, created_at) VALUES (?,?,?,?,?,1,?)",
                           (name, email, "Workspace owner" if first else "New sign-up", role, sub, now_iso()))
                audit.log(db, name, "Access", "First owner created" if first else "Sign-up awaiting access", name, "Success",
                          f"{email or sub} signed in for the first time" + ("; became the workspace owner" if first else "; an admin must give them a role"), "users", None, "action")
            db.commit()
        except Exception:
            db.rollback()
            raise
        row = db.execute("SELECT * FROM team_members WHERE auth_user_id = ?", (sub,)).fetchone()
    return row


def _dev_person(db, config):
    row = db.execute("SELECT * FROM team_members WHERE name = ? COLLATE NOCASE", (config["CURRENT_USER"],)).fetchone()
    base = {"id": row["id"] if row else None, "name": config["CURRENT_USER"], "email": row["email"] if row else "", "roleKey": "owner",
            "role": "Owner", "permissions": rbac.permissions_of("owner"), "active": True}
    return base


def forget_people():
    with _lock:
        _people.clear()


def authenticate(config):
    """The signed-in person for this request, or AuthError."""
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        raise AuthError("Sign in required.")
    claims = verify_token(header[7:].strip(), config)
    remember = bool(config.get("RESPONSE_CACHE"))          # only worth it (and only safe to assume) when the database is far away
    if remember:
        with _lock:
            known = _people.get(claims["sub"])
        if known and known[0] > time.time():
            return known[1]
    person = _lookup_person(claims, config)
    if remember:
        with _lock:
            _people[claims["sub"]] = (time.time() + PEOPLE_TTL, person)
    return person


def _lookup_person(claims, config):
    if claims.get("iss") == DEMO_ISSUER:                  # a demo session maps to exactly its own account: no email matching, no sign-up
        account = demo_account(str(claims["sub"]).removeprefix("demo:"))
        row = get_db().execute("SELECT * FROM team_members WHERE auth_user_id = ?", (claims["sub"],)).fetchone() if account else None
        if row is None:
            raise AuthError("Your session is not valid. Sign in again.")
    else:
        row = resolve_person(get_db(), claims, config)
    if not row["active"]:
        raise AuthError("This account has been deactivated. Ask an admin.", 403)
    return _person(row)


def current():
    return g.get("user") if has_request_context() else None


def user_name():
    """The name to record as the actor. The signed-in person, or CURRENT_USER outside a request (background work, demo mode)."""
    u = current()
    return u["name"] if u else current_app.config["CURRENT_USER"]


def role_key():
    u = current()
    return u["roleKey"] if u else "owner"


def init_auth(app):
    @app.before_request
    def gate():
        if request.method == "OPTIONS" or not request.path.startswith("/api/"):
            return None
        config = app.config
        kind = rbac.classify(request.method, request.path)
        if not config.get("AUTH_REQUIRED"):
            g.user = _dev_person(get_db(), config) if kind[0] != "public" else None
            return None
        if kind[0] == "public":
            return None
        try:
            g.user = authenticate(config)
        except AuthError as e:
            return jsonify(error=str(e)), e.status
        role = g.user["roleKey"]
        if role == "pending" and kind[0] != "signed_in":
            return jsonify(error="Your account is waiting for an admin to give you access.", code="pending"), 403
        if kind[0] == "unmapped":
            return jsonify(error="This action has no permission rule, so it is refused."), 403
        if kind[0] == "perm" and kind[1] not in g.user["permissions"]:
            return jsonify(error=f"Your role ({g.user['role']}) can't do this. It needs “{rbac.PERMISSIONS.get(kind[1], kind[1])}”.", code="forbidden", permission=kind[1]), 403
        return None
