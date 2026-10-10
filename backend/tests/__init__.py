import os

# The background scheduler is for the real app; tests drive the engine themselves.
os.environ.setdefault("WORKFLOW_SCHEDULER", "0")
# Most tests drive agent tasks straight through; the control-plane tests switch plan review on themselves.
os.environ.setdefault("PLAN_REVIEW", "off")
