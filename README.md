# Nexus

## Configure Gemini

The backend can use either local Ollama or Google's Gemini API. To use Gemini, put the API key in the root `.env` file (never commit that file) and set:

```dotenv
AI_PROVIDER=gemini
GEMINI_API_KEY=INPUT
GEMINI_MODEL=gemini-3.8-flash
```

Restart the backend after changing `.env`. Check the connection at `GET /api/ai/status`; the response reports the selected provider, configured model, and whether the API key can access it. Gemini status checks only request model metadata and do not generate a billable response. The key stays in the backend environment and is not sent to the frontend.

To keep using a local model, set `AI_PROVIDER=ollama` and configure `OLLAMA_HOST` and `OLLAMA_MODEL` instead.
