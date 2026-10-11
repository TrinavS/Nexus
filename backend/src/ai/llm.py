"""The configured model, in one place. Call `configure(app.config)` once at startup."""
from . import gemini, ollama

_cfg = {"provider": "ollama", "host": "http://localhost:11434", "model": "qwen2.5:7b",
        "api_key": "", "timeout": 120}


def configure(config):
    provider = str(config.get("AI_PROVIDER", "ollama")).strip().lower()
    _cfg.update(provider=provider if provider in ("ollama", "gemini") else "ollama",
                host=config.get("OLLAMA_HOST", "http://localhost:11434"),
                model=config.get("GEMINI_MODEL", "gemini-3.8-flash") if provider == "gemini" else config.get("OLLAMA_MODEL", "qwen2.5:7b"),
                api_key=config.get("GEMINI_API_KEY", ""), timeout=config.get("OLLAMA_TIMEOUT", 120))


def model_name():
    return _cfg["model"]


def status():
    if _cfg["provider"] == "gemini":
        return gemini.status(_cfg["api_key"], _cfg["model"])
    result = ollama.status(_cfg["host"], _cfg["model"])
    result["provider"] = "ollama"
    result["configured"] = True
    return result


def chat_json(messages, schema):
    if _cfg["provider"] == "gemini":
        return gemini.chat_json(_cfg["api_key"], _cfg["model"], messages, schema, _cfg["timeout"])
    return ollama.chat_json(_cfg["host"], _cfg["model"], messages, schema, _cfg["timeout"])


def chat_text(messages, num_predict=300):
    if _cfg["provider"] == "gemini":
        return gemini.chat_text(_cfg["api_key"], _cfg["model"], messages, _cfg["timeout"], num_predict)
    return ollama.chat_text(_cfg["host"], _cfg["model"], messages, _cfg["timeout"], num_predict)


def warm_up():
    """Load local models into memory; never make a billable request during app startup."""
    if _cfg["provider"] != "ollama":
        return
    try:
        ollama.chat_text(_cfg["host"], _cfg["model"], [{"role": "user", "content": "ok"}], timeout=_cfg["timeout"], num_predict=1)
    except ollama.OllamaError:
        pass
