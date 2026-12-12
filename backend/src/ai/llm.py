"""The configured model, in one place. Call `configure(app.config)` once at startup."""
import threading
import time

from . import gemini, ollama, unorouter

_cfg = {"provider": "ollama", "host": "http://localhost:11434", "model": "qwen2.5:7b",
        "api_key": "", "base_url": "https://api.unorouter.com/v1", "timeout": 120,
        "fallbacks": [], "budget": 25, "used": None}
_down = {"until": 0.0}           # when Gemini last failed every model, requests skip it for a short while instead of each waiting on it
_lock = threading.Lock()
PAUSE_AFTER_FAILURE = 30         # seconds


def configure(config):
    provider = str(config.get("AI_PROVIDER", "ollama")).strip().lower()
    _cfg.update(provider=provider if provider in ("ollama", "gemini", "unorouter") else "ollama",
                host=config.get("OLLAMA_HOST", "http://localhost:11434"),
                model=(config.get("UNOROUTER_MODEL", "gemini-3.6-flash:free") if provider == "unorouter"
                       else config.get("GEMINI_MODEL", "gemini-3.8-flash") if provider == "gemini"
                       else config.get("OLLAMA_MODEL", "qwen2.5:7b")),
                api_key=config.get("UNOROUTER_API_KEY", "") if provider == "unorouter" else config.get("GEMINI_API_KEY", ""),
                base_url=config.get("UNOROUTER_BASE_URL", "https://api.unorouter.com/v1"),
                timeout=config.get("OLLAMA_TIMEOUT", 120),
                fallbacks=list(config.get("GEMINI_FALLBACK_MODELS") or []), budget=int(config.get("GEMINI_BUDGET", 25)), used=None)


def model_name():
    return _cfg["used"] or _cfg["model"]


def status():
    if _cfg["provider"] == "unorouter":
        return unorouter.status(_cfg["base_url"], _cfg["api_key"], _cfg["model"])
    if _cfg["provider"] == "gemini":
        return gemini.status(_cfg["api_key"], _cfg["model"])
    result = ollama.status(_cfg["host"], _cfg["model"])
    result["provider"] = "ollama"
    result["configured"] = True
    return result


def _gemini(call):
    """Run `call(model, timeout)` against Gemini, riding out the service being busy.

    An overloaded model (503) is retried once, then the next model in GEMINI_FALLBACK_MODELS is tried. The whole attempt is
    capped at the configured budget so a hanging service can't hold a request for minutes, and after a total failure Gemini is
    skipped for a short while so the next requests go straight to the built-in rules. Auth errors and bad output are not retried here."""
    if time.time() < _down["until"]:
        raise gemini.GeminiUnavailable("Gemini is busy right now; using the built-in rules for a moment.")
    deadline = time.time() + _cfg["budget"]
    models = [_cfg["model"], *[m for m in _cfg["fallbacks"] if m != _cfg["model"]]]
    last = None
    for model in models:
        for attempt in (0, 1):
            left = deadline - time.time()
            if left < 2:
                break
            try:
                out = call(model, min(_cfg["timeout"], 12, left))
                with _lock:
                    _cfg["used"] = model
                return out
            except gemini.GeminiModelUnavailable as exc:      # this key can't use the model: go to the next one
                last = exc
                break
            except gemini.GeminiUnavailable as exc:           # busy or unreachable: one more try, then the next model
                last = exc
                if attempt == 0 and deadline - time.time() > 4:
                    time.sleep(0.7)
                else:
                    break
    _down["until"] = time.time() + PAUSE_AFTER_FAILURE
    raise last or gemini.GeminiUnavailable("Gemini did not answer in time.")


def chat_json(messages, schema):
    if _cfg["provider"] == "unorouter":
        result = unorouter.chat_json(_cfg["base_url"], _cfg["api_key"], _cfg["model"], messages, schema, _cfg["timeout"])
        _cfg["used"] = _cfg["model"]
        return result
    if _cfg["provider"] == "gemini":
        return _gemini(lambda model, timeout: gemini.chat_json(_cfg["api_key"], model, messages, schema, timeout))
    return ollama.chat_json(_cfg["host"], _cfg["model"], messages, schema, _cfg["timeout"])


def chat_text(messages, num_predict=300):
    if _cfg["provider"] == "unorouter":
        result = unorouter.chat_text(_cfg["base_url"], _cfg["api_key"], _cfg["model"], messages, _cfg["timeout"], num_predict)
        _cfg["used"] = _cfg["model"]
        return result
    if _cfg["provider"] == "gemini":
        return _gemini(lambda model, timeout: gemini.chat_text(_cfg["api_key"], model, messages, timeout, num_predict))
    return ollama.chat_text(_cfg["host"], _cfg["model"], messages, _cfg["timeout"], num_predict)


def warm_up():
    """Load local models into memory; never make a billable request during app startup."""
    if _cfg["provider"] != "ollama":
        return
    try:
        ollama.chat_text(_cfg["host"], _cfg["model"], [{"role": "user", "content": "ok"}], timeout=_cfg["timeout"], num_predict=1)
    except ollama.OllamaError:
        pass
