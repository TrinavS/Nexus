from flask import Blueprint, current_app

from ..ai.ollama import status

ai_bp = Blueprint("ai", __name__, url_prefix="/api/ai")


@ai_bp.get("/status")
def ai_status():
    """Is Ollama reachable and is the configured model pulled?"""
    return status(current_app.config["OLLAMA_HOST"], current_app.config["OLLAMA_MODEL"])
