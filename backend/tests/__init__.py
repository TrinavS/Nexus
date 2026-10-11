import os

# The background scheduler is for the real app; tests drive the engine themselves.
os.environ.setdefault("WORKFLOW_SCHEDULER", "0")
# Most tests drive agent tasks straight through; the control-plane tests switch plan review on themselves.
os.environ.setdefault("PLAN_REVIEW", "off")
os.environ.setdefault("AUTH_REQUIRED", "0")       # the older tests are about features, not sign-in; backend/tests/test_rbac.py turns it on
os.environ.setdefault("DEMO_LOGIN", "0")           # demo accounts are opt-in; test_demo_login switches them on
os.environ.setdefault("AI_PROVIDER", "ollama")        # tests never call a hosted model, whatever the local .env says
os.environ.setdefault("RESPONSE_CACHE", "0")             # tests see live data; test_cache turns it on
