"""The configured model, in one place. Call `configure(app.config)` once at startup."""
from . import ollama

_cfg = {"host": "http://localhost:11434", "model": "qwen2.5:7b", "timeout": 120}


def configure(config):
    _cfg.update(host=config["OLLAMA_HOST"], model=config["OLLAMA_MODEL"], timeout=config["OLLAMA_TIMEOUT"])


def model_name():
    return _cfg["model"]


def chat_json(messages, schema):
    return ollama.chat_json(_cfg["host"], _cfg["model"], messages, schema, _cfg["timeout"])


def chat_text(messages, num_predict=300):
    return ollama.chat_text(_cfg["host"], _cfg["model"], messages, _cfg["timeout"], num_predict)


def warm_up():
    """Load the model into memory so the first real task isn't slow. Never raises."""
    try:
        ollama.chat_text(_cfg["host"], _cfg["model"], [{"role": "user", "content": "ok"}], timeout=_cfg["timeout"], num_predict=1)
    except ollama.OllamaError:
        pass
