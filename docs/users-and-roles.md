# Users and roles

Everyone signs in with an email and password. All signed-in users share one workspace: they see the same products, runs and results. Their role decides what they can change.

| Role | Can |
|---|---|
| **Admin** | Everything, plus add, change and remove users |
| **Tester** | Add and delete products, start assessments, start/stop sandboxes, run checks, set the Live URL, change App settings |
| **Viewer** | Read only: products, results, logs, evidence |

## First run

With no users yet, opening AgnoGuard shows **Create the admin account**. The first person to submit it becomes the admin; after that the screen is gone (`POST /auth/setup` answers 409).

Do this right after installing. Until then anyone who can open the page can claim the admin account (the API is reachable from this PC only).

## Day to day

- **Add someone:** **Users → Add user**: name, email, role, a first password (at least 10 characters). Give them the email and password.
- **Change a role:** pick it in the list. It applies to their next request.
- **Turn off / delete:** they are signed out at once and can't sign in. Turning off keeps the account so it can be turned back on. Past actions stay in the audit log either way.
- **Forgotten password:** an admin sets a new one (**New password**). The user is signed out everywhere.
- **Own password:** user menu (top right) → **Password**. Other browsers are signed out.
- There is always at least one active admin: the last admin can't be demoted, turned off or deleted. Nobody can delete themselves.

## How it's protected

| What | How |
|---|---|
| Passwords | scrypt (N=2¹⁴, r=8, p=1, 16-byte salt), never stored or logged in plain text. Minimum 10 characters |
| Session | Random 256-bit token in an `HttpOnly`, `SameSite=Strict` cookie on `/api`. Only its SHA-256 is stored. The frontend never sees it |
| Session length | Ends after 12 idle hours or 7 days (`AGNOGUARD_SESSION_*`), on sign-out, password change, or when an admin turns the user off |
| Wrong passwords | Same answer for unknown email and wrong password ("Wrong email or password."). 5 wrong tries for one email, or 20 from one address, in 15 minutes → "Too many wrong passwords. Try again in N min." |
| Cross-site requests | Every change needs the `X-AgnoGuard-Client` header, which other sites can't send (CORS) |
| Roles | Checked by the backend on every request. A viewer's POST/PUT/DELETE is refused in one central place (`current_user`), so a new endpoint can't forget it. User management also needs `require_admin`. The UI only hides buttons |
| Audit log | Sign-in, failed sign-in (email only), setup, password changes, user changes. Never passwords or tokens |

## API

| Method & path | Who | Body | Returns |
|---|---|---|---|
| `GET /auth/status` | anyone | – | `{ setupNeeded, user \| null }` |
| `POST /auth/setup` | first run only | `{ name, email, password }` | user (201) + cookie; 409 once done |
| `POST /auth/login` | anyone | `{ email, password }` | user + cookie; 401 wrong, 429 too many tries |
| `POST /auth/logout` | anyone | – | 204, cookie cleared |
| `PUT /auth/password` | signed in | `{ currentPassword, newPassword }` | 204 |
| `GET /users` | admin | – | `{ items: [{ id, name, email, role, active, createdAt, lastLoginAt }] }` |
| `POST /users` | admin | `{ name, email, role, password }` | user (201); 409 email taken |
| `PUT /users/{id}` | admin | any of `{ name, role, active, password }` | user; 409 last admin |
| `DELETE /users/{id}` | admin | – | 204; 409 yourself / last admin |

Every other endpoint answers 401 when not signed in, and 403 for a viewer's change.

## Not yet

- Single sign-on (Google, Microsoft, SAML) and two-factor sign-in.
- Email invitations and "forgot password" by email (needs email sending, Phase 12).
- Per-product access (everyone sees every product).
- Sign-in limits are kept in memory: they reset when the backend restarts.
