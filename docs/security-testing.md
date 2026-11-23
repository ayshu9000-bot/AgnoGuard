# Security checks (Phase 8)

The **Security** check scans the product's source for problems that tests can't see: leaked secrets, unsafe code, vulnerable packages and risky configuration. It can also look at the running app (passively). Findings appear in the run page like any other result.

## What it scans

| Scan | Tool (pinned) | Finds | Needs network |
|---|---|---|---|
| Secrets | Gitleaks v8.21.2 | API keys, passwords, tokens in the code | No |
| Code | Semgrep 1.99.0 (`p/default` rules) | Unsafe patterns: `eval`, shell injection, weak crypto, SQL built from strings | Yes (rules) |
| Dependencies | OSV-Scanner v1.9.2 and Trivy 0.58.1 | Packages with known vulnerabilities, with the version that fixes them | Yes (databases) |
| Configuration | Trivy | Dockerfile, Kubernetes, Terraform mistakes (for example running as root) | Yes (databases) |
| Running app (optional) | ZAP 2.15.0 baseline | Missing security headers, cookie flags, information leaks | The app |

The same vulnerability found by OSV-Scanner and Trivy is listed once.

## How it runs

- **It needs no sandbox and no Live URL.** It reads the source, so it works for libraries and desktop apps too.
- **It starts by itself** when the assessment includes Security and the source is ready (after API, UI and performance). Turn off with `AGNOGUARD_AUTO_SECURITY_SCAN=false`.
- **Run** on the product page opens a dialog: pick the scans, and optionally **Running app**. The first run downloads the scanner images (about 3.2 GB for the source scans, plus 3.4 GB for ZAP the first time you scan the running app).
- The running-app scan is **passive**: it opens pages and reads responses (a one-minute spider). It never attacks, never sends data-changing requests, and is refused on Production targets. It is never started automatically.

## Results

| Result | Meaning |
|---|---|
| **Failed**, with severity critical / high / medium / low | A finding. The row shows the rule, **Where** (file and line, or URL) and **How to fix** when the tool knows |
| **Passed** "Secrets: nothing found" | The scanner ran and found nothing in what it looked at. It's not a proof |
| **Skipped** | Nothing to scan (for example no `requirements.txt` or `package.json` for OSV-Scanner) |
| **Error / Blocked** | The scanner couldn't run (Docker off, image download failed, report unreadable). **Never a pass**; the row says "nothing was checked here" |
| **Inconclusive** "more findings" | A scanner found more than the limit (default 100 per scan). The full report is in the evidence |

The run page shows counts per severity and how many scanners ran. Evidence: each scanner's JSON report and output, with size and SHA-256.

Severity: Semgrep ERROR = high, WARNING = medium; Gitleaks = high; OSV/Trivy use the database's rating (CVSS 9+ critical, 7+ high, 4+ medium); ZAP risk 3/2/1 = high/medium/low (informational notes are only counted).

## Safety

- Scanners never run the product's code; they only read files.
- Each scanner runs in its own throwaway container: all capabilities dropped, no new privileges, 2 GB memory, 2 CPUs, 512 processes, no host folders, no Docker socket. The source is copied in with `docker cp` and only the report is copied out. Containers are removed after each scan.
- Gitleaks runs with **no network**. Semgrep, OSV-Scanner and Trivy need the internet to download rules and vulnerability databases; no secrets or product settings are passed to them. Only package names and versions go to the OSV API.
- ZAP runs as root inside its container with one added capability (`DAC_OVERRIDE`), because it must write its report. It joins the sandbox's network for a sandbox app, or uses the normal network for a Live URL.
- Trivy's database is cached in the Docker volume `agnoguard-trivy-cache` (no product data).
- **Reports are scrubbed before they're stored:** Semgrep's copied source lines and matched values, Trivy's code snippets and ZAP's response evidence are removed, and Gitleaks runs with `--redact`. A test plants a secret and checks it isn't in any stored file.

## Limits

- Pattern-based code scanning finds known bad patterns, not every flaw. No findings is not "secure".
- Dependency scans need dependency files (lockfiles give the best results). Packages guessed from imports aren't scanned.
- Passive web scanning doesn't test logins, forms or business logic.
- No fix suggestions from AI yet. Findings at high or above make the assessment FAIL ([reports.md](reports.md)).
- Scans of a large repo can take several minutes. The whole check stops at 15 minutes (`maxSeconds`, 2–30 min).

## Options (API)

`POST /products/{id}/test-runs` with `capability: "security"`:

| Option | Default | Notes |
|---|---|---|
| `secrets`, `code`, `dependencies`, `config` | true | Which source scans to run |
| `web` | false | Passive scan of the running app (needs a sandbox or non-production Live URL) |
| `webMinutes` | 1 | 1–5, spider time |
| `maxSeconds` | 900 | 120–1800, limit for the whole check |
| `maxFindings` | 100 | 10–500 listed per scan |

## Verified

Real runs in Docker (tests in `backend/tests/test_security_adapter.py`):
- A small project with a hard-coded AWS key, `eval` and `shell=True` code, `django==2.2.0` and a Dockerfile: all four scanners ran, found the secret, the unsafe code, the vulnerable packages and the Dockerfile problem, and no stored file contained the secret value.
- ZAP baseline against a live local app: ran, report stored.
- Scanner containers are all removed afterwards.
