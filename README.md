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

## Production Docker deployment

The Docker Compose deployment builds the frontend, runs the Flask backend under Gunicorn, persists local SQLite data in a named volume, and puts Caddy in front for automatic HTTPS. It also works with the configured PostgreSQL database. Before deploying:

1. Set `PUBLIC_HOST` to a DNS name pointing to the server and `PUBLIC_URL` to its `https://` URL, without a trailing slash. Ports 80 and 443 must be reachable from the internet for Caddy to issue certificates.
2. Set `SECRET_KEY` to a random value at least 32 characters long. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
3. Set `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` to the Supabase project URL and its **anon/publishable** key. These are compiled into the browser app; never use a service-role key here.
4. Set `UNOROUTER_API_KEY` in `.env` for the server-side AI provider. Keep `.env` private.

Start or update the deployment with:

```sh
docker compose up --build -d
```

Check containers with `docker compose ps`, backend logs with `docker compose logs -f backend`, and the app at `https://PUBLIC_HOST`. The backend is private to the Docker network; Caddy is the public HTTPS entry point. SQLite data and Caddy certificates persist in named volumes when containers are recreated. `docker compose down -v` deletes those volumes.

Production Compose disables demo login, seeded sample data, and simulation/test-clock controls. Configure real email and other external integrations before relying on those features. The backend uses one Gunicorn worker because the app's workflow scheduler runs inside the backend process.
