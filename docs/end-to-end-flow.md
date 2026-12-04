# How AgnoGuard Works: End-to-End Process

AgnoGuard is an automated testing and security platform. You give it an application (Web, API, or Mobile), and it safely inspects the code, runs automated tests and security scans in isolated environments, and gives you a clear **Pass / Fail** report.

---

## Big Picture Flow

```mermaid
flowchart LR
    A[1. Upload App] --> B[2. Discover Stack & Folders]
    B --> C[3. Start Safe Sandbox]
    C --> D[4. Agents & Tools Run Checks]
    D --> E[5. Watch Live in UI]
    E --> F[6. Final Verdict & Report]
```

---

## Step 1: Add Your Application
You start by clicking **Add Product** and choosing one of three ways to bring your app in:
- **GitHub Link:** Paste a repository URL (public, or private with a token).
- **ZIP File:** Upload your project source code as a `.zip`.
- **Mobile Package:** Upload an Android (`.apk` / `.aab`) or iOS (`.ipa`) file directly.

AgnoGuard safely checks the upload for bad paths or zip bombs before unpacking it.

---

## Step 2: Automatic Discovery & Folder Structure
Before running anything, AgnoGuard reads the files to understand what your app is built with:
- **Languages & Frameworks:** Python (FastAPI, Flask, Django), Node.js (React, Next.js, Express), PHP, React Native, Flutter, Android, or iOS.
- **API Specs & Tests:** Looks for OpenAPI/Swagger files, Dockerfiles, and existing test configs (`pytest`, `jest`, `.maestro/`, etc.).
- **Folder Structure:** Maps out your project's folders and files so you can browse them directly in the **Stack & Application Profile** section.

---

## Step 3: Safe Isolated Environment (Sandbox)
Untrusted code is never run directly on your main system without protection:
- **For Web & API Apps:** AgnoGuard builds your app inside an isolated **Docker container** with no internet access and strict CPU/memory limits. (Or you can provide a **Live URL** if the app is already running somewhere.)
- **For Mobile Apps (Android):** AgnoGuard boots a clean, wiped **Android Emulator** with Wi-Fi and mobile data turned off so the app cannot leak data outside.

---

## Step 4: AI Agents & Testing Tools Run
Once the app is ready, the **Orchestrator Agent** assigns the right team of agents and tools:

| Team / Agent | What It Checks | Tools Used |
|---|---|---|
| **QA Lead Agent** | Unit tests, API endpoints, speed/load, and UI screens | **Pytest** (unit tests), **Schemathesis** (API contracts), **Locust** (load), **Playwright / Browser Use** (web UI), **Maestro** (mobile UI) |
| **Security Lead Agent** | Code bugs, leaked secrets, vulnerable packages, and mobile permissions | **Semgrep** (code), **Gitleaks** (secrets), **OSV-Scanner** (dependencies), **Trivy** (configs), **ZAP** (web), **Mobile Manifest Audit** |
| **DevOps Lead Agent** | Container health, startup checks, or mobile build/signing readiness | **Docker Readiness** / **Mobile Signing Check** |

- If any **AI agent** or **tool** hits an error (such as missing AI credits or a failing test), AgnoGuard shows the exact error clearly instead of hiding it.

---

## Step 5: Watch Everything Live in the UI
While the checks run, you can monitor everything in real time on the Product Detail page:
- **Workflow Graph:** Shows each stage pulsing while active. Click any node to see plain-English steps, and click any **planned/assigned** step to see what was planned.
- **Separate Tool Logs:** Every tool (`Pytest`, `Schemathesis`, `Browser Use`, `Maestro`, `Semgrep`, etc.) has its own dedicated log tab.
- **Timeline & Tests:** Shows live counters (**Running**, **Passed**, **Failed**, **Blocked**) and the exact chronological order of which agent and tool worked when.
- **Live App & UI Preview:** Displays the running web app side-by-side in an embedded preview along with captured UI screenshots.

---

## Step 6: Final Verdict & Report
When all checks finish:
1. **Evidence Auditor Agent** verifies the SHA-256 hash of every log and result to make sure nothing was tampered with.
2. **Policy Engine Agent** applies fixed severity rules (AI never guesses the final verdict) to decide **PASS**, **FAIL**, or **INCONCLUSIVE**.
3. AgnoGuard builds a downloadable **HTML & PDF Report** in the **Reports** section with all findings and evidence.
