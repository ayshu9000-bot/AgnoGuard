# AgnoGuard

Autonomous Application Assurance, Security Scanning & UI Testing Platform for **Web**, **API**, **Mobile (Android APK)**, and **Hybrid (Capacitor / Ionic)** applications.

---

## Overview

AgnoGuard inspects uploaded source archives (`.zip`), GitHub repositories, or mobile packages (`.apk`, `.aab`, `.ipa`), builds and runs supported web/hybrid apps in isolated Docker sandboxes, and executes automated **UI**, **API**, **Security**, **Performance**, and **Deployment Readiness** checks with evidence-backed reporting.

### Core Capabilities
- **Safe Intake & Discovery:** Validates ZIP/GitHub/APK inputs against path traversal and zip bombs, detects languages, frameworks, databases, and classifies scope (`full-stack`, `frontend-only`, `backend-only`, `mobile-app`, `mobile-artifact`).
- **Isolated Sandbox Execution:** Builds Node.js, Python (FastAPI, Flask, Django, Streamlit), PHP, and custom `Dockerfile` projects in Docker (with optional gVisor `runsc` isolation) and auto-provisions PostgreSQL, MySQL, MongoDB, or Redis sidecars.
- **Security & Vulnerability Testing:**
  - **Source & Supply Chain (Dockerized):** Gitleaks, Semgrep, OSV-Scanner, Trivy, Hadolint.
  - **Web DAST:** OWASP ZAP baseline (passive) + Playwright / Browser Use UI exploration.
  - **Mobile Security (OWASP MASVS / MASTG):** Binary AXML `AndroidManifest.xml` & `Info.plist` checks, `network_security_config.xml`, deep links, WebView/TLS static patterns, optional MobSF REST integration, and runtime Logcat / `SharedPreferences` / network leakage checks.
  - **API Security:** Schemathesis OpenAPI fuzzing, read-only `GET` chaining, and two-account BOLA/IDOR (`OWASP-API1:2023`) & Auth (`OWASP-API2:2023`) checks.
- **Mobile & Web UI Automation:**
  - **Web / Hybrid:** Playwright & Browser Use with AI-assisted manual-input wall analysis (`login`, `phone-login`, `otp`, `captcha`).
  - **Android:** ADB + UIAutomator + Maestro safe BFS crawler with self-healing locators, PNG visual diffing, and deterministic Markdown + Maestro YAML CI export.

---

## Prerequisites

- **Python** `3.12+`
- **Node.js** `20+` & `npm`
- **Docker Desktop** (for sandboxed builds, databases, and security scanners)
- **Optional (Mobile UI Testing):** Android SDK (`adb`, `emulator`), JDK 17, Maestro CLI
- **Optional (Deep APK Analysis):** Running MobSF instance (`AGNOGUARD_MOBSF_URL`, `AGNOGUARD_MOBSF_API_KEY`)

---

## How to Run

### Option 1: One-Click Startup (Windows)
From the repository root, run:
```powershell
.\start-agnoguard.ps1
```
*(Or double-click `start-agnoguard.cmd`.)*

This script automatically:
1. Cleans up any stale processes on ports `8000` and `5173`.
2. Starts Docker Desktop and the PostgreSQL container (`ensure-database.ps1`).
3. Copies `backend/.env.example` to `backend/.env` on first run.
4. Launches the **FastAPI backend** on `http://127.0.0.1:8000` and the **Vite frontend** on `http://localhost:5173`.

---

### Option 2: Manual Startup

#### 1. Configure Environment
```powershell
cd backend
copy .env.example .env
```
Edit `backend/.env` as needed:
- `AGNOGUARD_AI_PROVIDER` / `AGNOGUARD_AI_API_KEY` / `AGNOGUARD_AI_MODEL` — AI provider settings (OpenRouter, Anthropic, Ollama, or custom OpenAI-compatible endpoint).
- `AGNOGUARD_DATABASE_URL` — PostgreSQL connection string (leave empty to use local SQLite in `backend/data/agnoguard.db`).
- `AGNOGUARD_GITHUB_TOKEN` — Optional GitHub PAT for private repositories and higher API rate limits.
- `AGNOGUARD_MOBSF_URL` / `AGNOGUARD_MOBSF_API_KEY` — Optional MobSF REST API for deep APK static analysis.
- `AGNOGUARD_ANDROID_SDK_DIR` / `AGNOGUARD_MAESTRO_PATH` / `AGNOGUARD_JAVA_HOME` — Optional paths for Android emulator & Maestro UI testing.

#### 2. Start the Backend (FastAPI)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 3. Start the Frontend (React + Vite)
In a second terminal:
```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser.

---

## Project Structure

```text
AgnoGuard/
├── backend/
│   ├── app/
│   │   ├── api/              # FastAPI REST & SSE endpoints
│   │   ├── agent_platform/   # Agent registry, tools & model providers
│   │   ├── deployments/      # Release passport & deployment strategies
│   │   ├── iam/              # Auth, RBAC & OIDC provider
│   │   ├── intelligence/     # App understanding & LLM providers
│   │   ├── orchestration/    # LangGraph workflows & approvals
│   │   ├── products/         # Intake, discovery, preflight & mobile helpers
│   │   ├── sandbox/          # Docker recipes, runtimes & DB sidecars
│   │   └── testing/          # UI/API/Security/Mobile adapters & evidence
│   ├── migrations/           # Alembic database migrations
│   └── .env.example          # Environment variable template
├── frontend/
│   └── src/                  # React + TypeScript + Vite UI
├── ensure-database.ps1       # PostgreSQL container bootstrap script
├── start-agnoguard.ps1       # Full-stack PowerShell launcher
└── start-agnoguard.cmd       # Windows batch launcher
```
