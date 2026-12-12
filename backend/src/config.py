import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path):
    """Minimal .env reader; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_dotenv(ROOT_DIR / ".env")


class Config:
    PORT = int(os.getenv("PORT", "6050"))
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-me")
    # "sqlite" (a local file, the default) or "postgres" (Supabase). Having DATABASE_URL set does not switch anything on by itself.
    DB_BACKEND = os.getenv("DB_BACKEND", "sqlite").strip().lower()
    DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
    DB_SCHEMA = os.getenv("DB_SCHEMA", "").strip()
    # Reuse read-only API answers for a few seconds (see cache.py): "auto" = only with PostgreSQL, "1" always, "0" never.
    RESPONSE_CACHE = {"1": True, "0": False}.get(os.getenv("RESPONSE_CACHE", "auto").strip(), "auto")
    DATABASE_PATH = os.getenv("DATABASE_PATH", str(ROOT_DIR / "backend" / "data" / "nexus.db"))
    CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]

    # AI provider (Ollama local, Gemini API, or UnoRouter's OpenAI-compatible API)
    AI_PROVIDER = os.getenv("AI_PROVIDER", "ollama").strip().lower()
    OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    # Tried in order when the main model is overloaded (HTTP 503) or hangs; the whole AI call is capped at GEMINI_BUDGET seconds.
    GEMINI_FALLBACK_MODELS = [m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash,gemini-3.1-flash-lite").split(",") if m.strip()]
    GEMINI_BUDGET = int(os.getenv("GEMINI_BUDGET", "25"))
    UNOROUTER_API_KEY = os.getenv("UNOROUTER_API_KEY", "").strip()
    UNOROUTER_BASE_URL = os.getenv("UNOROUTER_BASE_URL", "https://api.unorouter.com/v1").strip().rstrip("/")
    # Keep the :free suffix: the client rejects any UnoRouter model that could spend account balance.
    UNOROUTER_MODEL = os.getenv("UNOROUTER_MODEL", "gemini-3.6-flash:free").strip()

    # Create demo tasks/approvals/audit events on first run (workspace config is always created)
    SEED_DEMO_DATA = os.getenv("SEED_DEMO_DATA", "0") == "1"

    # Enforce plan limits (the billing tests turn this on; other tests run without limits)
    MARKETING_SIMULATE = os.getenv("MARKETING_SIMULATE", "1") == "1"   # the 'advance time' test control; off in production
    BILLING_SIMULATE = os.getenv("BILLING_SIMULATE", "1") == "1"   # the test-clock buttons; turn off in production
    BILLING_ENFORCE = os.getenv("BILLING_ENFORCE", "1") == "1"

    # Opens/clicks/unsubscribes on marketing emails are simulated; turn off for predictable numbers
    MARKETING_SIMULATE_ENGAGEMENT = os.getenv("MARKETING_SIMULATE_ENGAGEMENT", "1") == "1"

    # Where the public registration pages live (used in emails and invitations)
    PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:5173")
    WEBINAR_SIMULATE = os.getenv("WEBINAR_SIMULATE", "1") == "1"   # test clock + simulated attendance; off in production
    PUBLIC_RATE_LIMIT_PER_MIN = int(os.getenv("PUBLIC_RATE_LIMIT_PER_MIN", "20"))

    # Omnichannel inbox: the "simulate an incoming message" control, and background AI triage of new messages
    INBOX_SIMULATE = os.getenv("INBOX_SIMULATE", "1") == "1"
    INBOX_AI_AUTO = os.getenv("INBOX_AI_AUTO", "1") == "1"
    # These channels are intentionally paused while provider setup is pending.
    INBOX_PAUSED_CHANNELS = {c.strip().lower() for c in os.getenv("INBOX_PAUSED_CHANNELS", "whatsapp,messenger").split(",") if c.strip()}

    # Outbound inbox email. Credentials are supplied in the environment or root .env file.
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM = os.getenv("SMTP_FROM", "").strip()
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "1") == "1"       # STARTTLS, usually port 587
    SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "0") == "1"       # implicit TLS, usually port 465
    SMTP_TIMEOUT = int(os.getenv("SMTP_TIMEOUT", "20"))

    # Automations: the background scheduler (schedules, delays, retries), events from other modules, the 'advance time' test control,
    # and WORKFLOW_SYNC (run each automation inline instead of in a background thread; the tests use it)
    WORKFLOW_SCHEDULER = os.getenv("WORKFLOW_SCHEDULER", "1") == "1"
    WORKFLOW_EVENTS = os.getenv("WORKFLOW_EVENTS", "1") == "1"
    WORKFLOW_SIMULATE = os.getenv("WORKFLOW_SIMULATE", "1") == "1"
    WORKFLOW_SYNC = os.getenv("WORKFLOW_SYNC", "0") == "1"

    # Task execution
    STEP_DELAY = float(os.getenv("STEP_DELAY", "0.8"))  # seconds between steps so progress is visible in the UI
    OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))
    OLLAMA_WARMUP = os.getenv("OLLAMA_WARMUP", "1") == "1"  # preload the model at startup
    CURRENT_USER = os.getenv("CURRENT_USER", "Sarah Chen")  # who acts when AUTH_REQUIRED is off (the single-user demo mode)

    # Sign-in (Supabase Auth) and roles. AUTH_REQUIRED=0 switches all checks off and everyone acts as CURRENT_USER with the Owner role.
    AUTH_REQUIRED = os.getenv("AUTH_REQUIRED", "1") == "1"
    SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()                      # blank: worked out from a Supabase DATABASE_URL
    AUTH_AUDIENCE = os.getenv("AUTH_AUDIENCE", "authenticated")
    AUTH_BOOTSTRAP_EMAIL = os.getenv("AUTH_BOOTSTRAP_EMAIL", "").strip()      # if set, only this email can become the first Owner
    # Demo accounts on the sign-in page: pick one of four people and go in, with no password. For demos only: anyone who can reach the
    # app can become any of them, so never enable this where the data matters.
    DEMO_LOGIN = os.getenv("DEMO_LOGIN", "0") == "1"
    DEMO_LOGIN_HOURS = int(os.getenv("DEMO_LOGIN_HOURS", "8"))
    AUTH_TRUST_UNVERIFIED_EMAIL = os.getenv("AUTH_TRUST_UNVERIFIED_EMAIL", "0") == "1"   # dev only: skip the "email confirmed" check
