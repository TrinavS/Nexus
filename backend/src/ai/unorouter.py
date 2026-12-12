"""Small OpenAI-compatible client for UnoRouter's free chat models."""
import json
import ssl
import urllib.error
import urllib.request

from .ollama import OllamaBadOutput, OllamaError, OllamaUnavailable


class UnoRouterError(OllamaError):
    """UnoRouter rejected a request or returned an unusable response."""


class UnoRouterUnavailable(OllamaUnavailable):
    """UnoRouter could not be reached or is temporarily unavailable."""


class UnoRouterBadOutput(OllamaBadOutput):
    """UnoRouter returned a response that could not be used."""


def _tls_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _request(base_url, api_key, path, payload=None, timeout=120):
    if not api_key:
        raise UnoRouterError("UNOROUTER_API_KEY is not configured.")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_tls_context()) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise UnoRouterError("UnoRouter rejected the API key or the model is not allowed for this key.") from exc
        if exc.code == 429 or exc.code >= 500:
            raise UnoRouterUnavailable(f"UnoRouter is temporarily unavailable (HTTP {exc.code}).") from exc
        raise UnoRouterError(f"UnoRouter request failed (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UnoRouterUnavailable("Could not reach UnoRouter. Check the network and try again.") from exc
    except json.JSONDecodeError as exc:
        raise UnoRouterBadOutput("UnoRouter returned an invalid JSON response.") from exc


def _assert_free_model(model):
    # Make accidental paid-model configuration fail closed; :free requests never use account balance.
    if not str(model).endswith(":free"):
        raise UnoRouterError("UnoRouter is restricted to free models. Configure a model ending in :free.")


def _messages(messages, schema=None):
    out = [dict(m) for m in messages]
    if schema is not None:
        instruction = "Return one JSON object matching this schema, with no markdown: " + json.dumps(schema, separators=(",", ":"))
        system = next((m for m in out if m.get("role") == "system"), None)
        if system:
            system["content"] = str(system.get("content", "")) + "\n\n" + instruction
        else:
            out.insert(0, {"role": "system", "content": instruction})
    return out


def chat_json(base_url, api_key, model, messages, schema, timeout=120):
    _assert_free_model(model)
    data = _request(base_url, api_key, "/chat/completions", {
        "model": model,
        "messages": _messages(messages, schema),
        "stream": False,
        "response_format": {"type": "json_object"},
    }, timeout)
    try:
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        result = json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise UnoRouterBadOutput("UnoRouter did not return a usable JSON object.") from exc
    if not isinstance(result, dict):
        raise UnoRouterBadOutput("UnoRouter JSON response was not an object.")
    return result


def chat_text(base_url, api_key, model, messages, timeout=120, num_predict=300):
    _assert_free_model(model)
    data = _request(base_url, api_key, "/chat/completions", {
        "model": model,
        "messages": _messages(messages),
        "stream": False,
        "max_tokens": num_predict,
    }, timeout)
    try:
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    except (KeyError, IndexError, TypeError) as exc:
        raise UnoRouterBadOutput("UnoRouter returned no usable text response.") from exc
    if not isinstance(content, str) or not content.strip():
        raise UnoRouterBadOutput("UnoRouter returned an empty response.")
    return content.strip()


def status(base_url, api_key, model):
    result = {"provider": "unorouter", "configured": bool(api_key), "reachable": False,
              "model": model, "modelAvailable": False}
    if not api_key:
        result["error"] = "UNOROUTER_API_KEY is not configured."
        return result
    if not str(model).endswith(":free"):
        result["error"] = "UnoRouter is restricted to free models; the model must end in :free."
        return result
    try:
        data = _request(base_url, api_key, "/models", timeout=10)
    except UnoRouterError as exc:
        result.update(reachable=True, error=str(exc))
    except UnoRouterUnavailable as exc:
        result["error"] = str(exc)
    else:
        result["reachable"] = True
        result["modelAvailable"] = any(m.get("id") == model for m in data.get("data", []) if isinstance(m, dict))
        if not result["modelAvailable"]:
            result["error"] = "The configured free model is not available to this API key."
    return result
