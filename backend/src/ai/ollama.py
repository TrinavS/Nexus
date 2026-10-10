"""Tiny Ollama client (stdlib only)."""
import json
import urllib.error
import urllib.request


class OllamaError(Exception):
    pass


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
        raise OllamaError(str(e)) from e


def chat_json(host, model, messages, schema, timeout=120):
    """Ask the model for JSON constrained by `schema`; returns the parsed object."""
    data = _request(
        host,
        "/api/chat",
        {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": schema,
            "keep_alive": "30m",
            "options": {"temperature": 0},
        },
        timeout=timeout,
    )
    try:
        return json.loads(data["message"]["content"])
    except (KeyError, json.JSONDecodeError, TypeError) as e:
        raise OllamaError(f"Model returned unusable output: {e}") from e


def status(host, model):
    try:
        models = [m["name"] for m in _request(host, "/api/tags", timeout=3).get("models", [])]
    except OllamaError as e:
        return {"reachable": False, "model": model, "modelAvailable": False, "error": str(e)}
    return {"reachable": True, "model": model, "modelAvailable": model in models, "installed": models}
