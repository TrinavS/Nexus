"""A short-lived cache for read-only API answers, so a page that polls every few seconds doesn't pay the database round trips each time.

With a remote database every query costs a network round trip (about 0.3 s to Supabase from far away), and the app polls a dozen
endpoints every 5 s, several components asking for the same one. Answers are kept per person for a few seconds. Any write
(POST/PUT/PATCH/DELETE) through this server empties the cache at once, so your own changes show immediately; changes made in the
background (an AI task finishing, a scheduled workflow) show up when the short lifetime ends.
"""
import re
import threading
import time

from flask import Response, g, request

_lock = threading.Lock()
_store = {}          # (person, path?query) -> (expires, status, body, content_type)

# Seconds a GET answer may be reused. First match wins. Anything not listed is never cached.
LIFETIMES = [
    (r"/api/me", 30), (r"/api/auth/(roles|demo-accounts)", 300), (r"/api/ai/(status|capabilities)", 60),
    (r"/api/dashboard/stats", 8), (r"/api/notifications", 8), (r"/api/agents", 15), (r"/api/settings", 30),
    (r"/api/billing(/(plans|test-cards))?", 20), (r"/api/integrations", 30), (r"/api/knowledge", 30),
    (r"/api/analytics/(overview|trajectory)", 60), (r"/api/predictive/.*", 60),
    (r"/api/crm/(summary|stages|contacts)", 10), (r"/api/orders/state", 10), (r"/api/inventory/(summary|stock)", 10),
    (r"/api/team/(members|dashboard)", 10), (r"/api/nba/queue", 15), (r"/api/recovery/(queue|rules)", 15),
    (r"/api/marketing/(campaigns|meta)", 10), (r"/api/webinars", 10), (r"/api/workflows(/(templates|catalog))?", 15),
    (r"/api/approvals", 4), (r"/api/inbox/conversations", 4),
]
_COMPILED = [(re.compile(p + r"/?$"), ttl) for p, ttl in LIFETIMES]


def lifetime(path):
    return next((ttl for rx, ttl in _COMPILED if rx.match(path)), 0)


def clear():
    with _lock:
        _store.clear()


def init_cache(app):
    @app.before_request
    def serve_cached():
        if request.method != "GET" or not app.config.get("RESPONSE_CACHE") or not request.path.startswith("/api/"):
            return None
        if not lifetime(request.path):
            return None
        person = (g.get("user") or {}).get("id") or (g.get("user") or {}).get("name") or ""
        g.cache_key = (person, request.full_path)
        with _lock:
            hit = _store.get(g.cache_key)
        if hit and hit[0] > time.time():
            g.cache_hit = True
            return Response(hit[2], status=hit[1], content_type=hit[3])
        return None

    @app.after_request
    def remember(res):
        if not request.path.startswith("/api/") or not app.config.get("RESPONSE_CACHE"):
            return res
        if request.method != "GET":
            clear()                                           # something changed: nothing cached may be shown any more
            from . import auth
            auth.forget_people()
        elif g.get("cache_key") and not g.get("cache_hit") and res.status_code == 200 and res.mimetype == "application/json" and not res.direct_passthrough:
            ttl = lifetime(request.path)
            if ttl:
                with _lock:
                    if len(_store) > 500:
                        _store.clear()
                    _store[g.cache_key] = (time.time() + ttl, res.status_code, res.get_data(), res.content_type)
        return res
