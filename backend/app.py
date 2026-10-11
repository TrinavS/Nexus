import os
import threading

from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from .src.ai import llm
from .src.config import Config
from .src.auth import init_auth
from .src.cache import init_cache
from .src.db import init_db
from .src.routes.agents import agents_bp
from .src.routes.ai_routes import ai_bp
from .src.routes.approvals import approvals_bp
from .src.routes.audit import audit_bp
from .src.routes.billing import billing_bp
from .src.routes.crm import crm_bp
from .src.routes.inventory import inventory_bp
from .src.routes.marketing import marketing_bp
from .src.routes.settings import settings_bp
from .src.routes.webinars import public_bp, webinars_bp
from .src.routes.health import health_bp
from .src.routes.orders import orders_bp
from .src.routes.notifications import notifications_bp
from .src.routes.inbox import inbox_bp, inbox_public_bp
from .src.routes.tasks import tasks_bp
from .src.routes.workflows import workflows_bp
from .src.routes.workspace import workspace_bp
from .src.routes.analytics import analytics_bp
from .src.routes.predictive import predictive_bp
from .src.routes.nba import nba_bp
from .src.routes.team import team_bp
from .src.routes.auth_routes import auth_bp
from .src.routes.recovery import recovery_bp


def _choose_database(app, overrides):
    """SQLite unless PostgreSQL is asked for. A caller that passes its own DATABASE_PATH (the tests) always gets that SQLite file,
    unless NEXUS_TEST_PG names a scratch server, so a developer's DATABASE_URL can never be hit by a test run."""
    from .src import pg

    explicit_path = bool(overrides and "DATABASE_PATH" in overrides)
    test_url = os.getenv("NEXUS_TEST_PG", "")
    if explicit_path:
        if test_url:
            app.config.update(DB_BACKEND="postgres", DATABASE_URL=test_url, DB_SCHEMA=pg.schema_for(app.config["DATABASE_PATH"]))
        else:
            app.config["DB_BACKEND"] = "sqlite"
    if app.config["DB_BACKEND"] == "postgres" and not app.config["DATABASE_URL"]:
        raise RuntimeError("DB_BACKEND=postgres needs DATABASE_URL (set it in .env).")


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    app.url_map.strict_slashes = False    # /api/agents and /api/agents/ are the same thing: a redirect would drop the sign-in token
    if config:
        app.config.update(config)
    _choose_database(app, config)
    if app.config.get("RESPONSE_CACHE") in ("auto", None):
        app.config["RESPONSE_CACHE"] = app.config.get("DB_BACKEND") == "postgres"     # worth it only when the database is far away

    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})
    init_db(app)
    init_auth(app)
    init_cache(app)
    llm.configure(app.config)
    if app.config["OLLAMA_WARMUP"]:
        threading.Thread(target=llm.warm_up, daemon=True, name="ollama-warmup").start()

    for bp in (health_bp, ai_bp, agents_bp, tasks_bp, team_bp, approvals_bp, audit_bp, workspace_bp, workflows_bp, crm_bp, billing_bp, marketing_bp, settings_bp, webinars_bp, public_bp, inbox_bp, inbox_public_bp, notifications_bp, analytics_bp, predictive_bp, orders_bp, nba_bp, inventory_bp, recovery_bp, auth_bp):
        app.register_blueprint(bp)

    if app.config["WORKFLOW_SCHEDULER"]:
        from .src.automation.engine import start_scheduler
        start_scheduler(app)

    @app.after_request
    def no_cache(res):
        if request.path.startswith("/api/") and "Cache-Control" not in res.headers:
            res.headers["Cache-Control"] = "no-store"        # live data, and a cached redirect once dropped the sign-in token
        return res

    @app.errorhandler(HTTPException)
    def json_error(e):
        return jsonify(error=e.description), e.code

    return app

