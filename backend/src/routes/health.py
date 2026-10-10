from flask import Blueprint

health_bp = Blueprint("health", __name__, url_prefix="/api/health")

@health_bp.get("/")
def check_health():
    return {
        "health": "good"
    }