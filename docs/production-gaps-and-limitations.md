# Production Gaps & Limitations Analysis for AgnoGuard

> **Target Release:** Production Deployment Readiness Review  
> **Last Updated:** 2026-11-30  
> **Scope:** Full-stack audit across Backend, AI Orchestration, Sandbox Architecture, Security & Governance, Data Persistence, Frontend UI, and Infrastructure.

---

## Executive Summary

AgnoGuard is currently an advanced **single-node evaluation platform** operating on a local machine. While its static code analysis, security scanning containers (Semgrep, Gitleaks, OSV-Scanner, Trivy), and test adapters (Schemathesis, Locust, Playwright) are functional in controlled environments, significant architecture, security, and scalability **gaps prevent it from being production-ready for multi-tenant or enterprise SaaS use**.

```
┌────────────────────────────────────────────────────────────────────────┐
│                   CURRENT ARCHITECTURAL BOUNDARY                       │
├────────────────────────────────┬───────────────────────────────────────┤
│    SOLID / FUNCTIONAL          │       CRITICAL PRODUCTION GAPS        │
├────────────────────────────────┼───────────────────────────────────────┤
│ • Static app discovery         │ • Single-host, zero-HA architecture   │
│ • Local scanner container runs │ • Simulated agent lead responses      │
│ • Safe zip archive intake      │ • Simulated deployment orchestration  │
│ • Alembic PostgreSQL schema    │ • In-process ephemeral job queue      │
│ • Fixed-policy security checks │ • Lack of production SSO/MFA & RBAC   │
│ • Local evidence storage       │ • Unmanaged disk usage & local Docker  │
└────────────────────────────────┴───────────────────────────────────────┘
```

---

## 1. High-Severity Blockers to Production

| # | Domain | Limitation / Gap | Production Risk | Required Production Fix |
|---|---|---|---|---|
| **1.1** | **AI Workforce** | **Lead Agents are Mock Skeletons:** `QA Lead`, `Security Lead`, `DevOps Lead`, and `Orchestrator Agent` execute model calls, discard LLM responses, and return hardcoded mock payloads (`"needs-work"`, `"medium"`, `"healthy"`). | False sense of security; executive dashboards show "Completed" without real intelligence. | Wire LLM responses directly to structured Pydantic parser schemas (`structured_output.py`) and agent memory. |
| **1.2** | **Deployments** | **Deployment Strategies are Purely Simulated:** Blue-Green, Canary, and Rolling deployment features generate synthetic container IDs (`cnt_green_...`) and hardcoded metrics (CPU 14.5%, Mem 28.2%). | Cannot deploy, verify, or rollback actual production infrastructure. | Connect real Kubernetes / Helm / Docker Swarm or AWS ECS/Cloud deployment drivers. |
| **1.3** | **Architecture** | **Single Point of Failure (Single Host):** The FastAPI app, database, background thread workers, sandboxes, and file storage all run on one local machine. | A single server reboot or crash interrupts all runs; zero horizontal scalability. | Decouple backend API, worker nodes (Celery/Temporal/RQ), managed PostgreSQL (RDS/Cloud SQL), and object storage (S3/GCS). |
| **1.4** | **Queueing** | **In-Memory Thread-Based Worker Queue:** Background jobs (`app.jobs`) execute inside the FastAPI process using 2 local threads. | If the backend restarts, all active tests and scanner containers fail or become orphaned. | Migrate job queuing to Redis/RabbitMQ or an enterprise workflow orchestrator. |
| **1.5** | **Auth & Identity** | **No Enterprise SSO / MFA:** Only basic email/password authentication is wired up. The OIDC module (`iam/oidc.py`) is disconnected and relies on a hardcoded HMAC secret. | Non-compliant with SOC2, ISO 27001, and enterprise security policies. | Integrate real OpenID Connect (OIDC) / SAML 2.0 with Okta, Azure AD, or Google Workspace. |

---

## 2. Infrastructure & Sandbox Limitations

| Limitation | Current State | Production Implication | Remediation |
|---|---|---|---|
| **Host Docker Daemon Dependency** | Sandboxes mount the host Docker socket (`//./pipe/docker_engine` or `/var/run/docker.sock`). | Container escape vulnerabilities could compromise the host operating system. | Use isolated microVMs (Firecracker, AWS Fargate) or sandboxed container runtimes (gVisor / Kata Containers). |
| **Storage & Disk Exhaustion** | Product uploads and test workspace trees (`backend/data/workspaces`) are kept on disk indefinitely unless manually deleted. | Production servers will experience out-of-disk failures under continuous ingestion. | Implement TTL-based retention, automated artifact cleanup jobs, and cloud object storage (S3/GCS/MinIO). |
| **Network Egress Control** | Docker sandboxes lack dynamic network allowlisting. Current mode is all-or-nothing (`--internal` or open WAN). | Sandboxed applications cannot interact with external third-party APIs required for realistic test scenarios. | Deploy a managed Squid/Envoy egress proxy with domain allowlisting and mTLS inspection. |
| **Multi-Service / Docker Compose Apps** | Only monolithic apps or single services with basic databases (PG, MySQL, Redis, Mongo) are supported. Multi-container Compose setups are refused. | Complex modern microservice architectures cannot be assessed. | Implement Docker Compose / Kubernetes manifest parser to spin up ephemeral microservice test clusters. |

---

## 3. Testing Engine & Adapter Gaps

| Check Capability | Current Production Gaps | Recommended Enhancement |
|---|---|---|
| **API Contract Testing** | Requires an existing OpenAPI spec. No automated dynamic OpenAPI generation for Flask, PHP, or older Express APIs. Fuzzing relies on random payloads without state awareness. | Integrate runtime traffic sniffing to auto-generate OpenAPI 3.1 specs before contract testing. |
| **Performance Testing** | Locust adapter runs synthetic `GET` queries only with fixed IDs (`/users/1`). No authenticated load testing, POST forms, or multi-step checkout/order flows. | Support parameterized JMeter/k6/Locust scenarios with session preservation. |
| **UI Automated Testing** | Playwright adapter crawl is limited to 50 pages and shallow link traversal. No support for multi-factor authentication, reCAPTCHA, or OAuth redirect flows. | Add stateful session storage, storageState reuse, and intelligent form interaction. |
| **Security Scanning** | Static signature matching only (Semgrep, Gitleaks, OSV, Trivy). No reachability analysis (flags unused library vulnerabilities), no DAST with authenticated state, no automated pull request diff fixes. | Implement binary call-graph reachability analysis and AI-generated PR remediation diffs. |

---

## 4. Operational & Observability Gaps

```mermaid
flowchart TD
    subgraph Current Local Operations
        A[FastAPI Process] -->|In-Process Thread| B[Jobs Engine]
        A -->|Local Socket| C[Docker Engine]
        A -->|Local Dir| D[Data Filesystem]
        A -->|Local Disk| E[SQLite / Local Postgres]
    end
    subgraph Production Target Architecture
        F[Load Balancer] --> G[API Pods 1..N]
        G --> H[Managed Redis / RabbitMQ]
        H --> I[Worker Pods 1..N]
        I --> J[Isolated MicroVM Cluster]
        G --> K[Managed RDS PostgreSQL]
        G --> L[Cloud Object Storage S3]
    end
```

- **Logging & Auditing:** Logs are currently printed to stdout or local text files; no centralized log streaming (Elasticsearch, Loki, or Datadog).
- **Monitoring & Alerting:** Prometheus `/metrics` endpoint is implemented locally, but there are no pre-configured Grafana dashboards, PagerDuty alerts, or SLA tracking.
- **Email Notifications (Phase 12):** Assessment reports cannot be dispatched via SMTP/SendGrid/SES. Password reset and invitation emails are missing.
- **Database High Availability:** Single PostgreSQL instance on local Docker volume; no read replicas, automated failover, or off-site continuous WAL archiving.

---

## 5. Prioritized Production Roadmap

### Phase 1: Core Reliability & Decoupling (Immediate)
- [ ] Connect real LLM reasoning pipelines to lead agents (`qa_lead.py`, `security_lead.py`, `devops_lead.py`).
- [ ] Decouple background task execution from the web process using an external task broker (Redis + Celery / ARQ).
- [ ] Implement automated retention policies to purge stale workspaces and report PDFs.

### Phase 2: Security & Multi-Tenancy Hardening (Required for SaaS)
- [ ] Finalize OIDC SSO with OAuth2 / PKCE for corporate identity providers.
- [ ] Implement strict tenant data isolation at the storage level (per-tenant S3 prefixes or buckets).
- [ ] Replace standard Docker socket access with isolated container runners or gVisor sandbox profiles.

### Phase 3: Enterprise Features (Enterprise Tier)
- [ ] Connect email notifications (SendGrid / AWS SES) for automated PDF reports.
- [ ] Support real CI/CD deployment hooks (Kubernetes API, GitHub Actions integration).
- [ ] Implement automated vulnerability fix PR generation.
