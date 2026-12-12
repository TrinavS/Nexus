# Nexus

## Configure UnoRouter (free model)

The default provider is UnoRouter, configured to use `gemini-3.6-flash:free`. Paste your UnoRouter key after `UNOROUTER_API_KEY=` in the root `.env` file, then restart the backend. The key remains on the server and is never sent to the frontend. The backend rejects UnoRouter model IDs without the `:free` suffix, so a configuration mistake cannot route to a paid model.

```dotenv
AI_PROVIDER=unorouter
UNOROUTER_API_KEY=paste-your-key-here
UNOROUTER_BASE_URL=https://api.unorouter.com/v1
UNOROUTER_MODEL=gemini-3.6-flash:free
```

Check the connection at `GET /api/ai/status`; it checks the key's model list and reports whether the configured free model is available. Free model capacity can be rate limited or temporarily unavailable.

To use Google's Gemini API instead, set `AI_PROVIDER=gemini` and configure `GEMINI_API_KEY` and `GEMINI_MODEL`. To use a local model, set `AI_PROVIDER=ollama` and configure `OLLAMA_HOST` and `OLLAMA_MODEL`.

UnoRouter's API is OpenAI-compatible. Its free models may have provider-specific data retention terms; review UnoRouter and upstream provider policies before sending sensitive workspace information.

## AI workspace and database access

The configured AI provider only plans requests against backend-defined tools. The backend executes those tools using the same configured workspace database as the CRM and other product features; the model never receives the database URL, credentials, or arbitrary SQL access. Read access is available for CRM, billing, marketing, webinars, inbox, inventory, orders, team tasks, agent tasks, automations, approved knowledge, and pending approvals. CRM contact creation is a validated backend action. Credentials, authentication tokens, settings secrets, and raw system metadata are outside the AI-readable record set.

The root `.env` in this checkout selects `DB_BACKEND=postgres` and `DB_SCHEMA=nexus`, with a database URL configured. The URL itself stays private and `.env` remains ignored by Git. `GET /api/ai/status` reports the selected AI model and checks the configured database connection and read access to the AI-supported tables without returning secrets.
