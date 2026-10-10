"""Tiny Ollama client (stdlib only)."""
import json
import urllib.error
import urllib.request


class OllamaError(Exception):
    pass


class OllamaUnavailable(OllamaError):
    """Ollama can't be reached (not running, timed out). Retrying won't help."""


class OllamaBadOutput(OllamaError):
    """Ollama answered, but not with usable JSON. Worth one retry."""


def _request(host, path, payload=None, timeout=10):
    req = urllib.request.Request(
        host.rstrip("/") + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read())
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
        raise OllamaUnavailable(str(e)) from e


def _chat(host, model, messages, timeout, fmt=None, num_predict=None):
    options = {"temperature": 0}
    if num_predict:
        options["num_predict"] = num_predict
    payload = {"model": model, "messages": messages, "stream": False, "keep_alive": "30m", "options": options}
    if fmt:
        payload["format"] = fmt
    data = _request(host, "/api/chat", payload, timeout=timeout)
    try:
        return data["message"]["content"]
    except (KeyError, TypeError) as e:
        raise OllamaBadOutput(f"Unexpected response shape: {e}") from e


def chat_json(host, model, messages, schema, timeout=120):
    """Ask the model for JSON constrained by `schema`; returns the parsed object."""
    content = _chat(host, model, messages, timeout, fmt=schema)
    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        raise OllamaBadOutput(f"Model returned invalid JSON: {e}") from e


def chat_text(host, model, messages, timeout=120, num_predict=300):
    return _chat(host, model, messages, timeout, num_predict=num_predict).strip()


def status(host, model):
    try:
        models = [m["name"] for m in _request(host, "/api/tags", timeout=3).get("models", [])]
    except OllamaError as e:
        return {"reachable": False, "model": model, "modelAvailable": False, "error": str(e)}
    return {"reachable": True, "model": model, "modelAvailable": model in models, "installed": models}
