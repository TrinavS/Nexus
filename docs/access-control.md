# Sign-in and access roles

**Sign-in** is Supabase Auth. The browser signs in with supabase-js and sends its access token as `Authorization: Bearer ...`.
The backend only verifies that token against the project's public signing keys (JWKS, ES256/RS256); it never handles a password.

## Turning it on
1. Supabase dashboard -> Authentication -> Providers: enable Email (and Google if wanted). Turn **on** "Confirm email": Nexus ignores
   unconfirmed addresses so nobody can claim an existing person's role by typing their email.
2. `frontend/.env`: set `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` (the public anon key; never the service_role key).
3. Root `.env`: set `AUTH_REQUIRED=1` (optionally `AUTH_BOOTSTRAP_EMAIL=you@company.com` so only that address can become the first Owner).
4. Restart both servers and sign up. The first confirmed person becomes **Owner**; everyone after is **Pending** until an admin gives them a role
   (Team -> People). To pre-assign, add the person with their email first: when they confirm that email and sign in, they get that record.

`AUTH_REQUIRED=0` switches every check off (single-user demo mode: everyone acts as `CURRENT_USER` with the Owner role).

## Roles
| Role | Can |
|---|---|
| Owner | everything, including billing and other owners |
| Admin | settings, integrations, people and roles (only below their own level); not billing |
| Manager | approve AI actions and requests, authorise plans, launch campaigns, run/delete workflows, audit trail, knowledge base |
| Member | day-to-day work in CRM, inbox, orders, inventory, marketing drafts, webinars, team tasks; start AI tasks (cannot approve) |
| Viewer | read-only (no audit, billing or settings) |
| Pending | nothing |

Nobody except an Owner can decide an approval they requested themselves. The last active Owner cannot be demoted, and you cannot change your own role.

## How it is enforced
`backend/src/rbac.py` holds the roles and one table mapping every route to a permission. `backend/src/auth.py` checks it in a `before_request`
hook for all `/api/*` routes. A route with no rule is refused, and `backend/tests/test_rbac.py` fails if any route in the app has no rule.
Records and the audit trail use the signed-in person's name as the actor.

## Demo accounts
`DEMO_LOGIN=1` shows four people on the sign-in page (Sarah Chen: Owner, Maya Patel: Manager, James Wilson: Member, Ava Thompson: Viewer).
Click one to enter with that role, no password. Their sessions are short-lived tokens signed by Nexus itself (`DEMO_LOGIN_HOURS`, default 8).
**For demos only:** anyone who can reach the app can become any of them. Leave it off (`0`) wherever the data matters. A demo token never
links to a real account by email, and a real sign-in with one of those names blocks that demo account.
