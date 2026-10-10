import os

# The background scheduler is for the real app; tests drive the engine themselves.
os.environ.setdefault("WORKFLOW_SCHEDULER", "0")
