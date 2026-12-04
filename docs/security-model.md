# Security model

AgnoGuard handles untrusted code and sends real traffic to real apps. These are the rules it enforces, where, and why.

## Product code

| Rule | How | Where |
|---|---|---|
| Product code never runs on the host | Intake and discovery only read files. Builds and runs happen in Docker. | `products/`, `sandbox/` |
| Archives can't escape their folder | Path, symlink, device-name, size, file-count and zip-bomb checks | `products/intake.py` |
| The running app can't touch the host | No host folders, no Docker socket, no privileged mode, capabilities dropped, no-new-privileges, memory/CPU/process limits, localhost-only port | `sandbox/docker.py` |
| The running app has no internet | App and databases on an `--internal` Docker network; a pinned, locked-down `socat` relay is the only way in, from 127.0.0.1. Builds still download packages. Off only with `AGNOGUARD_SANDBOX_INTERNET=true` | `sandbox/docker.py`, `sandbox/service.py` |
| Databases next to the app are contained too | Same rules; 512 MB, 0.5 CPU; only `DAC_OVERRIDE`/`FOWNER` added for their entrypoints; the only shared mount is a per-product socket volume; removed with their data when the sandbox stops | `sandbox/services.py`, `sandbox/docker.py` |
| Nothing runs forever | Build 15 min, health 120 s, lifetime 30 min, cleanup on restart and delete | `sandbox/service.py` |
| The app's web pages never run in a browser on the host | The UI test's browser runs in its own container: no mounts, capabilities dropped, no-new-privileges, non-root, 1 GB / 1 CPU / 512 processes, removed after the run. Screenshots are stored only if they are real PNGs. | `sandbox/docker.py`, `testing/adapters/ui_adapter.py` |
| The product's own test scripts aren't run on the host | AgnoGuard's own locustfile is used; repo start commands only run inside the container | `testing/adapters/` |
| Start commands are validated | `uvicorn` targets must look like `module:app` | `sandbox/recipe.py` |

## Traffic to apps

| Rule | How |
|---|---|
| Only authorised targets | A live URL needs an explicit "I'm allowed to test this app"; it's recorded with time and user. The sandbox is ours by definition. |
| Production is read-only and manual | Against a live URL marked Production only read-only checks run, and only when a person starts them. Load tests, write requests and form submits are refused, even approved. The test login is not used unless the run was approved. |
| No credentials in URLs, no cloud metadata, no link-local addresses | `validate_target_url` |
| Read-only by default | API: GET/HEAD/OPTIONS unless approved. Performance: GET only. UI: the browser's network guard stops POST/PUT/DELETE/… unless form submits are approved (then only to the app); skips logout/delete-style links; test-login headers go to the app only. |
| AI can't act unchecked | AI journeys: the AI proposes one step as JSON; AgnoGuard checks it (element exists, text field, length, no submit without approval) and the browser checks again. The AI key stays in the backend; the AI gets redacted page text, never screenshots; page content is treated as untrusted. The AI never decides a failure. |
| State changes need approval | `allowStateChanging` + approval tick, else 422 |
| Load is capped | Users ≤ 50, duration ≤ 300 s, total ≤ 100 req/s; above 20 users / 120 s / 25 req/s needs approval |
| Tests stop at safety limits | Time limits, process kill at limit + 60 s, Locust safety stop at > 50% errors |
| No redirects followed by test tools | `--max-redirects 0`, `allow_redirects=False` |

## Security scanners

| Rule | How |
|---|---|
| Scanners only read the product | Source is copied into a throwaway container with `docker cp` (never mounted); nothing from the product is executed |
| Scanner containers are limited | All capabilities dropped, no-new-privileges, 2 GB, 2 CPUs, 512 processes, no Docker socket, removed after the scan. ZAP alone adds `DAC_OVERRIDE` (root, to write its report) | `sandbox/docker.py` |
| Gitleaks has no network | `--network none`. The others need rules or vulnerability databases; no secrets or product settings are passed in |
| Hadolint (deployment) | Same container limits; no network; reads Dockerfiles only | are fixed (`docker.SCANNER_IMAGES`); upgrades are deliberate |
| Reports don't carry the owner's code or secrets | Semgrep source lines, Trivy snippets and ZAP response evidence are removed before storing; Gitleaks uses `--redact`; tested with a planted secret | `security_parsers.py` |
| The web scan is passive | ZAP baseline only spiders and reads responses; never started automatically (on Production too) |
| A scanner that fails is never a pass | Errors, blocked and skipped scans stay non-passing; an unreadable report is an error, not "nothing found" |

Details: [security-testing.md](security-testing.md).

## Testing Agent (plans)

| Rule | How |
|---|---|
| The AI proposes, fixed code decides what may run | Reply must be JSON that fits a schema; only the four known checks; only allow-listed settings; each validated by the same option models and hard limits as a manual run | `planner.py` |
| The AI can't approve | `needsApproval` is computed from the settings; the plan is refused (422) without the owner's approval |
| Repository text never reaches the AI | Only structural facts (languages, frameworks, counts, what can run); the owner's request is redacted first |
| Plan actions are audited | Created, run, cancelled, and each run a plan starts |

Details: [testing-agent.md](testing-agent.md).

## Results and verdicts

| Rule | How |
|---|---|
| Nothing passes by default | Blocked, skipped, unsupported, errored and "no requests" all stay non-passing |
| AI never decides the verdict | PASS / FAIL / INCONCLUSIVE come from fixed rules in `policy.py` only ([reports.md](reports.md)). AI explanations and plans are advisory and never change a status. Unknown severities count as high. |
| Reports can't run app text | HTML-escaped; own CSP `default-src 'none'`; served with a CSP including `sandbox`, `nosniff`, `no-store`. Redacted again before storing (patterns + the product's secrets and test-login values) |
| PDF printing is contained | Chromium in the browser image with `--network none`, JavaScript off, every request aborted, capabilities dropped, non-root, resource caps, removed after. HTML in on stdin, PDF out on stdout; no shared folders |
| No check runs forever | Backstop `AGNOGUARD_CHECK_TIMEOUT_MINUTES` (90): the run is stopped and ends cancelled, never passed |
| What goes to the AI provider is limited | Failure explanations send only discovery facts, the generated Dockerfile and the redacted end of the logs; can be turned off (`AGNOGUARD_AI_EXPLAIN_FAILURES=false`) |
| Evidence is tamper-evident | Every artifact stored with size and SHA-256 |

## Secrets

| Rule | How |
|---|---|
| Secrets live only in `backend/.env` | AI key and GitHub token are read at start as `SecretStr`; the file is ignored by Git. The API can't set, change or return them ([configuration.md](configuration.md)). |
| Secrets are never returned | API returns only a masked hint (AI key) or "set / not set" (GitHub token) |
| Product settings are encrypted | App variables and test login headers are stored with Fernet (key in the data folder). Secret values: never returned (hint only), never in the audit log (name only) | `product_settings.py` |
| App secrets don't leak at start | Passed with a temporary `--env-file`, never as `--env` arguments; the file is deleted once the container has started; values are redacted from sandbox logs | `sandbox/service.py` |
| Test login values stay out of evidence | Removed from results, tool output and stored artifacts; Locust's stored config keeps header names only | `testing/adapters/` |
| GitHub token only goes to GitHub | Sent as a header on GitHub API requests; redirects to any other host are refused |
| Tools get a minimal environment | `tool_env()`: system paths only; Docker gets `ProgramFiles`/`ProgramData` too. No API keys. |
| Evidence and logs are redacted | `redact()`: Authorization/Cookie headers, Bearer tokens, `sk-ant-…`, GitHub tokens, AWS keys, JSON password/token fields, credentials in URLs |
| Tool output is never rendered as HTML | Shown as plain text; downloads use `application/octet-stream` + `nosniff` |

## The local API

| Rule | How |
|---|---|
| Not reachable from the network | Binds to `127.0.0.1` |
| Cross-site requests blocked | Every non-GET `/api` request needs the `X-AgnoGuard-Client` header (CORS only allows the app's origin) |
| Everything important is audited | `audit_log`: register, delete, target authorise/remove, assessments, sandbox start/stop/expiry, test runs, sign-in, user changes |
| Everyone signs in | Session cookie (`HttpOnly`, `SameSite=Strict`, hashed in the database); every endpoint except sign-in answers 401 without it |
| Roles are enforced by the backend | Admin / tester / viewer. Viewers' changes are refused centrally in `current_user`; user management needs `require_admin`. Details: [users-and-roles.md](users-and-roles.md) |
| Passwords | scrypt; 10+ characters; wrong-password limit per email and address |

## Supply chain

Testing tools are pinned exactly (`schemathesis==4.33.4`, `locust==2.47.0`); generated sandboxes use pinned base images (`node:22.12-alpine`, `python:3.12.8-slim`). Upgrades are deliberate.

### Tool execution gaps fixed (increment 2)

- **Self-approval:** `ToolExecutor` used to accept `"approved": true` from the agent's own arguments. Approval now comes only from the backend (`ExecutionContext.approved_tools`); the argument is ignored.
- **Allowlist in the executor:** `ExecutionContext.allowed_tools` (set from a custom agent's assigned tools by the runtime) is enforced by the executor itself, not only by the agent code.
- **Audit redaction:** tool arguments and outputs are now scrubbed at any depth (nested dicts/lists), not just top-level strings.
- Still open: wiring `approved_tools` to the real approval records, argument/target allowlists per tool, retry and output-size limits.
