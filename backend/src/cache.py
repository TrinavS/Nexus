"""A cache for read-only API answers, so a page that polls every few seconds doesn't pay the database round trips each time.

With a remote database every query costs a network round trip (about 0.3 s to Supabase from far away), and the app polls a dozen
endpoints every 5 s, several components asking for the same one. Answers are kept per person for up to a minute. Every committed write, whether it came from a request or from background work
(an AI task finishing, a scheduled workflow), empties the cache at once, so what you see is never older than the last change this
server made. Only changes made behind its back (directly in Supabase) wait for the lifetime to end.
"""
import re
import threading
import time

from flask import Response, g, request

_lock = threading.Lock()
_store = {}          # (person, path?query) -> (expires, status, body, content_type)
_generation = 0      # bumped by every clear(); an answer computed before a write is never stored after it

# Seconds a GET answer may be reused. First match wins. Anything not listed is never cached.
LIFETIMES = [
    (r"/api/me", 60), (r"/api/auth/(roles|demo-accounts)", 300), (r"/api/ai/(status|capabilities)", 60),
    (r"/api/dashboard/stats", 45), (r"/api/notifications", 30), (r"/api/search", 20), (r"/api/agents", 60), (r"/api/settings", 60),
    (r"/api/billing(/(plans|test-cards))?", 60), (r"/api/integrations", 60), (r"/api/knowledge", 60),
    (r"/api/analytics/(overview|trajectory)", 90), (r"/api/predictive/.*", 90),
    (r"/api/crm/(summary|stages|contacts)", 60), (r"/api/orders/state", 60), (r"/api/inventory/(summary|stock)", 60),
    (r"/api/team/(members|dashboard)", 60), (r"/api/nba/queue", 60), (r"/api/recovery/(queue|rules)", 60),
    (r"/api/marketing/(campaigns|meta)", 60), (r"/api/webinars", 60), (r"/api/workflows(/(templates|catalog))?", 60),
    (r"/api/approvals", 20), (r"/api/inbox/conversations", 20),
]
_COMPILED = [(re.compile(p + r"/?$"), ttl) for p, ttl in LIFETIMES]


def lifetime(path):
    return next((ttl for rx, ttl in _COMPILED if rx.match(path)), 0)


def clear():
    global _generation
    with _lock:
        _store.clear()
        _generation += 1


def init_cache(app):
    if app.config.get("RESPONSE_CACHE"):
        from . import pg
        pg.on_commit = clear     # background work (an AI task finishing, a scheduled workflow) clears the cache too, so answers can be kept longer

    @app.before_request
    def serve_cached():
        if request.method != "GET" or not app.config.get("RESPONSE_CACHE") or not request.path.startswith("/api/"):
            return None
        if not lifetime(request.path):
            return None
        person = (g.get("user") or {}).get("id") or (g.get("user") or {}).get("name") or ""
        g.cache_key = (person, request.full_path)
        g.cache_gen = _generation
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
                    if g.get("cache_gen") != _generation:
                        return res                         # a write landed while this answer was being built: it may already be stale
                    if len(_store) > 500:
                        _store.clear()
                    _store[g.cache_key] = (time.time() + ttl, res.status_code, res.get_data(), res.content_type)
        return res
