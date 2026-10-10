from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from .src.config import Config
from .src.db import init_db
from .src.routes.agents import agents_bp
from .src.routes.ai_routes import ai_bp
from .src.routes.approvals import approvals_bp
from .src.routes.audit import audit_bp
from .src.routes.health import health_bp
from .src.routes.tasks import tasks_bp
from .src.routes.workspace import workspace_bp


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config:
        app.config.update(config)

    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})
    init_db(app)

    for bp in (health_bp, ai_bp, agents_bp, tasks_bp, approvals_bp, audit_bp, workspace_bp):
        app.register_blueprint(bp)

    @app.errorhandler(HTTPException)
    def json_error(e):
        return jsonify(error=e.description), e.code

    return app


app = create_app()
