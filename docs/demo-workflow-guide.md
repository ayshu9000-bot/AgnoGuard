# AgnoGuard — Complete Application Workflow, Tech Stack, Tools & Agents Guide

> **Purpose:** A simple, demo-ready walkthrough explaining how AgnoGuard works from the moment a product is uploaded to the final report, what tools and tech stack power it, and what every AI agent does.

---

## 1. Tech Stack Overview

| Layer | Technology Used | What It Does |
| :--- | :--- | :--- |
| **Frontend (UI)** | React, TypeScript, Vite, Ant Design, Tailwind CSS | Dashboard, Option-First Workflow Builder, Live Pipeline Graph, Timeline, Findings, and Project Chatbot |
| **Backend (API & Engine)** | Python, FastAPI, Pydantic, SQLAlchemy | REST APIs, Server-Sent Events (SSE) live streaming, background jobs, and report generation |
| **Orchestration** | LangGraph (Multi-Node State Machine) | Coordinates multiple agents in sequence and parallel with human approval gates |
| **Database** | PostgreSQL (Docker, port `5433`) / SQLite (tests) | Stores products, assessments, workflow runs, execution events, findings, and reports |
| **AI / LLM Layer** | Configurable OpenAI-compatible / Anthropic / Ollama API (currently `google · gemini-3.1-flash-lite`) | Explains upload/build issues, tailors workflow plans, generates mobile/UI test journeys, and powers the per-project chatbot |
| **Sandboxes & Emulators** | Docker Desktop + Android Emulator (`agnoguard-sandbox`) | Runs untrusted apps, security scanners, Playwright browsers, and Android APKs safely in isolation |

---

## 2. Tools Used by AgnoGuard

| Category | Tool | What It Checks |
| :--- | :--- | :--- |
| **Unit & Functional** | `pytest` | Discovers and runs Python test suites in the uploaded source or repository |
| **API Testing** | `Schemathesis` | Fuzz-tests OpenAPI / Swagger endpoints against a running sandbox or Live URL |
| **Web UI Testing** | `Playwright` (Dockerized Chromium) + AI Journeys | Crawls pages, checks JS/console/HTTP errors, captures screenshots, and runs interactive flows |
| **Performance Testing** | `Locust` | Simulates concurrent users and measures response time / throughput |
| **Mobile Testing** | `Android Emulator` (`adb`) + `Maestro` + `mobile_security` | Installs `.apk`/`.aab` apps, runs AI-generated UI flows, captures screenshots, and checks mobile permissions/signing |
| **Security Scanning** | `Semgrep` (SAST), `Gitleaks` (Secrets), `OSV-Scanner` (Dependencies), `Trivy` (Containers/FS), `OWASP ZAP` (DAST) | Finds code vulnerabilities, leaked keys, vulnerable packages, and runtime web issues |
| **DevOps & Container** | `Docker Sandbox` + `Hadolint` + `DeploymentAdapter` | Lints Dockerfiles, verifies app startup/health probes, and checks mobile signing/readiness |
| **Reports** | Built-in HTML Generator + Playwright PDF Renderer | Produces downloadable HTML and PDF reports with embedded screenshots, findings, and AI explanations |

---

## 3. End-to-End Workflow (When a Product Is Uploaded)

```
Upload / Repo Link
       │
       ▼
1. Upload & Intake Inspector Agent  ──(if empty/damaged/no code)──► Stops early + AI explains how to fix
       │
       ▼
2. Stack & Architecture Discovery Agent  ──► Detects Web / API / Mobile (.apk/.ipa) + Languages & Frameworks
       │
       ▼
3. User Chooses Option First  ──► Testing (QA) | Security | Development/DevOps | Full Release Check
       │
       ▼
4. Orchestrator Agent  ──► Tailors plan to user's query & chosen option
       │
       ▼
5. Human Approval Gate (LangGraph Interrupt)  ──► Admin clicks "Approve & Run"
       │
       ├──────────────────────┬──────────────────────┐
       ▼                      ▼                      ▼
6a. QA Lead Agent      6b. Security Lead      6c. DevOps Lead
 (pytest, API, UI,      (Semgrep, Gitleaks,    (Dockerfile, health,
  Locust, Maestro)       OSV, Trivy, ZAP)       mobile readiness)
       │                      │                      │
       └──────────────────────┴──────────────────────┘
                              │
                              ▼
7. Evidence Auditor Agent  ──► Verifies all files & SHA-256 hashes on disk
                              │
                              ▼
8. Policy Engine Agent  ──► Applies fixed rules -> PASS / FAIL / INCONCLUSIVE
                              │
                              ▼
9. Final Report (HTML / PDF)  ──► Verdict + Findings + Embedded Screenshots + AI Explanations
```

### Step-by-Step Explanation for Your Demo

1. **Product Upload or Repository Link**
   - You can upload a **ZIP archive**, a **Mobile Package (`.apk`, `.aab`, `.ipa`)**, or link a **GitHub Repository** (and optionally add a **Live URL**).
   - AgnoGuard treats **uploaded files** and **repositories** separately so a single file or archive is never confused with a Git repository.

2. **Pre-Build Upload Check (`Upload & Intake Inspector Agent`)**
   - Before any test or build starts, this agent checks if the upload is empty, damaged (for example, an `.apk` saved as text), a nested archive, or missing source code.
   - If a problem is found, it stops immediately and generates a plain-English explanation + fix steps.

3. **Stack Detection (`Stack & Architecture Discovery Agent`)**
   - Scans the files to identify the **Application Type** (Web app, API service, Mobile app/package, Library), **Languages**, **Frameworks**, **Dockerfiles**, and **Start Commands**.

4. **Option-First Workflow Planning (`Orchestrator Agent`)**
   - On the product page, you first choose **what you want to do**: **Testing (QA)**, **Security**, **Development / DevOps**, or **Full Release Check**, and type your specific goal (for example, *"Test every form"*).
   - The **Orchestrator Agent** builds a custom multi-node LangGraph workflow only for the option you chose and pauses at the **Approval Gate** until an admin approves.

5. **Parallel Multi-Agent Execution**
   - **QA Lead Agent**: Runs unit tests (`pytest`), API tests (`Schemathesis`), Web UI tests (`Playwright`), load tests (`Locust`), or Mobile UI tests (`Android Emulator + Maestro`).
   - **Security Lead Agent**: Runs `Semgrep`, `Gitleaks`, `OSV-Scanner`, `Trivy`, `OWASP ZAP` (when approved), and mobile security checks.
   - **DevOps Lead Agent**: Lints Dockerfiles (`Hadolint`), checks deployment/source readiness, and probes health endpoints (or mobile signing/readiness).

6. **Audit & Final Decision (Deterministic — Never Guessed by AI)**
   - **Evidence Auditor Agent**: Verifies every generated log, JSON result, and screenshot against its SHA-256 hash on disk.
   - **Policy Engine Agent**: Uses fixed rules (not AI) to compute the final verdict:
     - **PASS**: All planned checks ran and no findings exceeded the fail severity limit.
     - **FAIL**: Findings exceeded the policy severity limit.
     - **INCONCLUSIVE**: One or more planned checks could not run (fail-closed safety gate).

7. **Report Export & Per-Project AI Chatbot**
   - When the run finishes, click **Report (HTML)** or **PDF** to download the full result document containing the **Verdict**, **Findings**, **AI Explanations**, and **Embedded Screenshots**.
   - On any product page, the **AgnoGuard Chatbot** (bottom-right icon, with voice input support) answers questions **strictly for that specific project** using live run telemetry, without hallucinating.

---

## 4. Quick Summary of Every Agent

| Agent | Role in One Sentence | Uses AI? |
| :--- | :--- | :--- |
| **Upload & Intake Inspector Agent** | Checks uploaded files/APKs for damage or missing code before build and explains how to fix them. | Yes (with built-in rule fallback) |
| **Stack & Architecture Discovery Agent** | Identifies languages, frameworks, Dockerfiles, and app type (Web vs. Mobile vs. API). | Yes / Rules |
| **Orchestrator Agent** | Turns your chosen option and prompt into a tailored multi-node workflow plan. | Yes (with deterministic fallback) |
| **QA Lead Agent** | Runs unit, API, web UI, performance, and mobile UI tests and collects screenshots/results. | Yes (for test journeys) |
| **Security Lead Agent** | Scans code, dependencies, secrets, containers, and mobile packages for security risks. | Yes / Scanners |
| **DevOps Lead Agent** | Checks Dockerfiles, build/deployment readiness, health endpoints, and mobile signing. | Yes / Fixed checks |
| **Evidence Auditor Agent** | Verifies artifact files and SHA-256 integrity so no fake or missing evidence passes. | No (fixed rules) |
| **Policy Engine Agent** | Decides the final `PASS` / `FAIL` / `INCONCLUSIVE` verdict from verified evidence. | No (fixed rules) |
| **Project Chatbot (`AgnoGuard`)** | Explains errors, workflow steps, and fixes in plain English for the currently open project. | Yes (grounded in live telemetry) |
