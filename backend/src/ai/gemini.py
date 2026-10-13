"""Small Gemini REST client. Uses the stdlib so the app has no extra SDK dependency."""
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .ollama import OllamaBadOutput, OllamaError, OllamaUnavailable

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"


def _tls_context():
    """Some Python installs (python.org builds on macOS) ship without root certificates, so every HTTPS call fails verification.
    Use certifi's bundle when it is installed; otherwise the system default."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class GeminiError(OllamaError):
    """The Gemini API answered but rejected the request."""


class GeminiUnavailable(OllamaUnavailable):
    """The Gemini API could not be reached or is temporarily unavailable."""


class GeminiBadOutput(OllamaBadOutput):
    """Gemini answered, but did not return usable content."""


class GeminiAuthenticationError(GeminiError):
    pass


class GeminiModelUnavailable(GeminiError):
    pass


def _request(api_key, path, payload=None, timeout=120):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    req = urllib.request.Request(API_ROOT + path, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_tls_context()) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            error_body = json.loads(exc.read().decode("utf-8", errors="replace"))
            message = error_body.get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            message = ""
        if exc.code in (401, 403):
            raise GeminiAuthenticationError("Gemini rejected the API key or the key lacks API access.") from exc
        if exc.code == 404:
            raise GeminiModelUnavailable("The configured Gemini model was not found or is unavailable for this API key.") from exc
        if exc.code == 429 or exc.code >= 500:
            raise GeminiUnavailable(f"Gemini API is temporarily unavailable (HTTP {exc.code}).") from exc
        detail = f": {message[:300]}" if message else ""
        raise GeminiError(f"Gemini API request failed (HTTP {exc.code}){detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        # Do not include request headers, credentials, or raw urllib diagnostics in app responses.
        raise GeminiUnavailable("Could not reach the Gemini API. Check the network and try again.") from exc
    except json.JSONDecodeError as exc:
        raise GeminiBadOutput("Gemini returned an invalid JSON response.") from exc


def _contents(messages):
    system = []
    contents = []
    for message in messages:
        text = str(message.get("content", ""))
        if not text:
            continue
        role = message.get("role", "user")
        if role == "system":
            system.append(text)
        else:
            contents.append({
                "role": "model" if role in ("assistant", "model") else "user",
                "parts": [{"text": text}],
            })
    return system, contents


def _generate(api_key, model, messages, timeout, generation_config=None):
    system, contents = _contents(messages)
    if not contents:
        raise GeminiBadOutput("Gemini request has no user or assistant content.")
    payload = {"contents": contents}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
    if generation_config:
        payload["generationConfig"] = generation_config

    data = _request(api_key, f"/models/{urllib.parse.quote(model, safe='')}:generateContent", payload, timeout)
    try:
        parts = data["candidates"][0]["content"]["parts"]
        answer = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    except (KeyError, IndexError, TypeError) as exc:
        raise GeminiBadOutput("Gemini returned no usable text candidate.") from exc
    if not answer.strip():
        raise GeminiBadOutput("Gemini returned an empty response.")
    return answer


def chat_json(api_key, model, messages, schema, timeout=120):
    """Request schema-constrained JSON and return the parsed object."""
    content = _generate(api_key, model, messages, timeout, {
        "responseMimeType": "application/json",
        "responseSchema": schema,
    })
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise GeminiBadOutput(f"Gemini returned invalid JSON: {exc}") from exc


def chat_text(api_key, model, messages, timeout=120, num_predict=300):
    return _generate(api_key, model, messages, timeout, {"maxOutputTokens": num_predict}).strip()


def status(api_key, model):
    """Check model access using a metadata GET; this does not generate or bill a response."""
    result = {
        "provider": "gemini",
        "configured": bool(api_key),
        "reachable": False,
        "model": model,
        "modelAvailable": False,
    }
    if not api_key:
        result["error"] = "GEMINI_API_KEY is not configured."
        return result
    try:
        info = _request(api_key, f"/models/{urllib.parse.quote(model, safe='')}", timeout=10)
    except GeminiAuthenticationError as exc:
        result.update(reachable=True, error=str(exc))
    except GeminiModelUnavailable as exc:
        result.update(reachable=True, error=str(exc))
    except GeminiUnavailable as exc:
        result["error"] = str(exc)
    except GeminiError as exc:
        result.update(reachable=True, error=str(exc))
    else:
        result["reachable"] = True
        methods = info.get("supportedGenerationMethods", [])
        result["modelAvailable"] = "generateContent" in methods
        if not result["modelAvailable"]:
            result["error"] = "The configured model does not support generateContent."
    return result
