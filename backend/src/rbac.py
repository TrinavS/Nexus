"""Roles, permissions, and which permission each API route needs.

A person has exactly one role (`team_members.role_key`). A role is a set of named permissions. Every `/api/*` route maps to one
permission here, in one table (`ROUTES`), and a test fails if any route in the app is missing from it, so a new endpoint can never
ship unprotected. Routes not listed are refused (default deny).
"""
import re

# permission -> what it lets a person do (shown on the Team page)
PERMISSIONS = {
    "analytics.read": "See dashboards, analytics, forecasts and agent activity",
    "crm.read": "See contacts, pipeline and timelines", "crm.write": "Add and edit contacts and notes", "crm.delete": "Delete contacts and sample data",
    "inbox.read": "Read conversations", "inbox.write": "Reply, assign and triage conversations",
    "orders.read": "See orders", "orders.write": "Add and change orders", "orders.delete": "Remove sample orders",
    "inventory.read": "See stock and movements", "inventory.write": "Adjust stock, transfer and add locations",
    "marketing.read": "See campaigns", "marketing.write": "Create and edit campaigns", "marketing.launch": "Launch, pause and resume campaigns",
    "marketing.delete": "Delete campaigns",
    "webinars.read": "See webinars", "webinars.write": "Create, edit and publish webinars", "webinars.delete": "Delete webinars",
    "workflows.read": "See workflows and runs", "workflows.write": "Create and edit workflows", "workflows.run": "Run, retry and cancel workflow runs",
    "workflows.delete": "Delete workflows", "workflows.manage": "Rotate webhook tokens and use test controls",
    "tasks.read": "See AI tasks and their trace", "tasks.create": "Start AI tasks and edit their plans",
    "tasks.execute": "Authorise, retry, reject or roll back an AI plan",
    "approvals.read": "See approval requests", "approvals.decide": "Approve or reject requests (never your own)",
    "knowledge.read": "Read the knowledge base", "knowledge.write": "Add and remove knowledge sources",
    "nba.read": "See next-best-action suggestions", "nba.use": "Edit, approve and reject suggestions",
    "recovery.read": "See the lead recovery queue", "recovery.write": "Change recovery status and create follow-up tasks",
    "team.read": "See the team and shared tasks", "team.work": "Create and update shared team tasks and comments",
    "team.manage": "Add people and change their access role",
    "audit.read": "See and export the audit trail",
    "billing.read": "See plan, usage and invoices", "billing.manage": "Change plan and payment method",
    "settings.read": "See workspace settings", "settings.edit": "Change workspace settings and AI controls",
    "integrations.read": "See integrations", "integrations.manage": "Switch integrations on and off",
}

_VIEW = {"analytics.read", "crm.read", "inbox.read", "orders.read", "inventory.read", "marketing.read", "webinars.read", "workflows.read",
         "tasks.read", "approvals.read", "knowledge.read", "nba.read", "recovery.read", "team.read", "integrations.read"}
_MEMBER = _VIEW | {"crm.write", "inbox.write", "orders.write", "inventory.write", "marketing.write", "webinars.write", "tasks.create",
                   "nba.use", "recovery.write", "team.work"}
_MANAGER = _MEMBER | {"crm.delete", "orders.delete", "marketing.launch", "marketing.delete", "webinars.delete", "workflows.write",
                      "workflows.run", "workflows.delete", "tasks.execute", "approvals.decide", "knowledge.write", "audit.read",
                      "billing.read", "settings.read"}
_ADMIN = _MANAGER | {"settings.edit", "integrations.manage", "team.manage", "workflows.manage"}
_OWNER = _ADMIN | {"billing.manage"}

ROLES = {
    "owner": {"label": "Owner", "rank": 50, "perms": _OWNER, "about": "Everything, including billing and who the other owners are."},
    "admin": {"label": "Admin", "rank": 40, "perms": _ADMIN, "about": "Settings, integrations and people. Cannot change billing or owners."},
    "manager": {"label": "Manager", "rank": 30, "perms": _MANAGER, "about": "Approves AI actions, launches campaigns, manages workflows."},
    "member": {"label": "Member", "rank": 20, "perms": _MEMBER, "about": "Day-to-day work. Can start AI tasks but not approve them."},
    "viewer": {"label": "Viewer", "rank": 10, "perms": _VIEW, "about": "Read-only."},
    "pending": {"label": "Pending", "rank": 0, "perms": set(), "about": "Signed up, waiting for an admin to give access."},
}
ASSIGNABLE = ("owner", "admin", "manager", "member", "viewer")
DEFAULT_ROLE = "member"


def permissions_of(role_key):
    return set(ROLES.get(role_key, ROLES["pending"])["perms"])


def rank(role_key):
    return ROLES.get(role_key, ROLES["pending"])["rank"]


# Routes that need no sign-in at all (token-protected webhooks and the public webinar page carry their own checks).
PUBLIC = [
    ("GET", r"/api/health/?"),
    ("POST", r"/api/public/inbox/[^/]+/messages"),
    ("GET", r"/api/public/webinars/[^/]+(/calendar\.ics)?"),
    ("POST", r"/api/public/webinars/[^/]+/register"),
    ("GET", r"/api/auth/demo-accounts"),                   # answers "enabled: false" unless DEMO_LOGIN=1
    ("POST", r"/api/auth/demo-login"),                     # 404 unless DEMO_LOGIN=1
    ("POST", r"/api/workflows/[^/]+/trigger"),            # authenticated by the workflow's secret token
]
# Any signed-in person, whatever their role (including `pending`).
SIGNED_IN = [("GET", r"/api/me/?"), ("GET", r"/api/auth/roles")]
# Any active role with access at all.
ANY_ROLE = [("GET", r"/api/search/?"), ("GET", r"/api/ai/(status|capabilities)"), ("GET", r"/api/notifications/?"), ("POST", r"/api/notifications/.+")]

# (methods, path regex, permission). First match wins, so specific rules come before general ones.
R = ROUTES = []


def _r(methods, pattern, perm):
    R.append((set(methods.split()), re.compile(pattern + r"$"), perm))


G, W, D = "GET", "POST PUT PATCH", "DELETE"
_r("GET", r"/api/(dashboard|analytics|agents|predictive)(/.*)?", "analytics.read")
_r("POST", r"/api/(analytics/report|predictive/insights)", "analytics.read")
_r("GET", r"/api/analytics/export", "analytics.read")

_r("DELETE", r"/api/crm/sample", "crm.delete")
_r("GET", r"/api/crm(/.*)?", "crm.read")
_r("DELETE", r"/api/crm/contacts/\d+/notes/\d+", "crm.write")
_r(D, r"/api/crm/contacts/\d+", "crm.delete")
_r(W, r"/api/crm(/.*)?", "crm.write")

_r("GET", r"/api/inbox(/.*)?", "inbox.read")
_r("POST PUT PATCH DELETE", r"/api/inbox(/.*)?", "inbox.write")

_r("DELETE", r"/api/orders/sample", "orders.delete")
_r("GET", r"/api/orders(/.*)?", "orders.read")
_r(W, r"/api/orders(/.*)?", "orders.write")

_r("GET", r"/api/inventory(/.*)?", "inventory.read")
_r(W, r"/api/inventory(/.*)?", "inventory.write")

_r("GET", r"/api/marketing(/.*)?", "marketing.read")
_r("POST", r"/api/marketing/campaigns/\d+/(launch|pause|resume|cancel)", "marketing.launch")
_r("POST", r"/api/marketing/simulate/.*", "workflows.manage")
_r(D, r"/api/marketing/campaigns/\d+", "marketing.delete")
_r("POST PUT PATCH", r"/api/marketing(/.*)?", "marketing.write")

_r("GET", r"/api/webinars(/.*)?", "webinars.read")
_r(D, r"/api/webinars/\d+", "webinars.delete")
_r("POST", r"/api/webinars/\d+/simulate.*", "workflows.manage")
_r(W, r"/api/webinars(/.*)?", "webinars.write")

_r("GET", r"/api/workflows(/.*)?", "workflows.read")
_r("POST", r"/api/workflows/[^/]+/rotate-token", "workflows.manage")
_r("POST", r"/api/workflows/(simulate/.*|tick)", "workflows.manage")
_r("POST", r"/api/workflows/(runs/\d+/(cancel|retry)|[^/]+/runs)", "workflows.run")
_r(D, r"/api/workflows/[^/]+", "workflows.delete")
_r(W, r"/api/workflows(/.*)?", "workflows.write")

_r("GET", r"/api/tasks(/.*)?", "tasks.read")
_r("POST", r"/api/tasks/[^/]+/(execute|reject-plan|retry|rollback)", "tasks.execute")
_r("POST PATCH", r"/api/tasks(/.*)?", "tasks.create")

_r("GET", r"/api/approvals/?", "approvals.read")
_r("POST", r"/api/approvals/[^/]+/(approve|reject)", "approvals.decide")

_r("GET", r"/api/knowledge/?", "knowledge.read")
_r("POST DELETE", r"/api/knowledge(/.*)?", "knowledge.write")

_r("GET", r"/api/nba(/.*)?", "nba.read")
_r("POST", r"/api/nba/contacts/\d+/recommendation", "nba.read")          # computes a suggestion; stores it, runs nothing
_r("POST PATCH", r"/api/nba(/.*)?", "nba.use")

_r("GET", r"/api/recovery(/.*)?", "recovery.read")
_r("POST PATCH PUT", r"/api/recovery(/.*)?", "recovery.write")

_r("GET", r"/api/team/(members|dashboard|approvals|tasks(/\d+)?)/?", "team.read")
_r("POST", r"/api/team/approvals/\d+/[^/]+", "approvals.decide")
_r("POST", r"/api/team/members", "team.manage")
_r("PATCH", r"/api/team/members/\d+", "team.manage")
_r("PUT", r"/api/auth/members/\d+/role", "team.manage")
_r("POST PATCH", r"/api/team/tasks(/.*)?", "team.work")

_r("GET", r"/api/audit(/.*)?", "audit.read")
_r("GET", r"/api/billing/(plans|test-cards)", "billing.read")
_r("POST", r"/api/billing/preview", "billing.read")
_r("GET", r"/api/billing(/.*)?", "billing.read")
_r("POST", r"/api/billing(/.*)?", "billing.manage")
_r("GET", r"/api/settings/?", "settings.read")
_r("PUT PATCH", r"/api/settings/?", "settings.edit")
_r("GET", r"/api/integrations/?", "integrations.read")
_r("PUT PATCH", r"/api/integrations/\d+", "integrations.manage")


def _matches(rules, method, path):
    return any(method == m and re.fullmatch(p, path) for m, p in rules)


def classify(method, path):
    """("public",) | ("signed_in",) | ("any_role",) | ("perm", name) | ("unmapped",) for a request."""
    path = path.rstrip("/") or "/"
    if _matches(PUBLIC, method, path):
        return ("public",)
    if _matches(SIGNED_IN, method, path):
        return ("signed_in",)
    if _matches(ANY_ROLE, method, path):
        return ("any_role",)
    for methods, pattern, perm in R:
        if method in methods and pattern.match(path):
            return ("perm", perm)
    return ("unmapped",)
