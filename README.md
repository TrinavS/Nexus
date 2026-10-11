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

## Gemini workspace and database access

Gemini only plans requests against backend-defined tools. The backend executes those tools using the same configured workspace database as the CRM and other product features; Gemini never receives the database URL, credentials, or arbitrary SQL access. Read access is available for CRM, billing, marketing, webinars, inbox, inventory, orders, team tasks, agent tasks, automations, approved knowledge, and pending approvals. CRM contact creation is a validated backend action. Credentials, authentication tokens, settings secrets, and raw system metadata are outside the AI-readable record set.

The root `.env` in this checkout selects `DB_BACKEND=postgres` and `DB_SCHEMA=nexus`, with a database URL configured. The URL itself stays private and `.env` remains ignored by Git. `GET /api/ai/status` reports the selected AI model and checks the configured database connection and read access to the AI-supported tables without returning secrets.
