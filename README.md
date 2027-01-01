# AKA Growth Engine

AI-powered business development and healthcare prospect intelligence platform for **AKA Innovations**.

Built as a **modular monolith + distributed workers-ready** architecture:
- **Backend (`apps/api`)**: Python FastAPI, SQLAlchemy 2, Pydantic v2, JWT RBAC, structured JSON logging, SQLite zero-config dev / PostgreSQL (`pgvector`) production.
- **Frontend (`apps/web`)**: Next.js 15 App Router, TypeScript strict mode, Tailwind CSS, restrained B2B SaaS UI covering all 12 modules.
- **Integrations (`integrations/`)**: Replaceable business discovery adapters (`openstreetmap`, `google_places`, `manual_csv`), SSRF-safe deterministic Website Auditor, and safe console email adapter.
- **AI Engine (`ai/`)**: Provider-neutral ModelGateway (`local` / `gemini` / `groq` / `openrouter`), explainable weighted Opportunity Scoring, evidence-grounded Personalization, and deterministic-first Reply Intelligence.

## Modules Implemented (12/12)

1. **Overview (`/overview`)** — KPIs, lifecycle funnel, geography/specialty breakdown, pending approvals, recent agent runs.
2. **Prospects (`/leads`, `/leads/[id]`)** — Search, filters, manual add, CSV import, deduplication, source provenance, score breakdown, audit & research triggers.
3. **Lead Discovery (`/discovery`)** — OpenStreetMap & Google Places adapters, discovery job history, deduplication metrics.
4. **Website Auditor (`/audits`, `/audits/[id]`)** — SSRF-safe crawler, deterministic HTML/SEO/SSL/mobile/conversion/accessibility checks with observed evidence.
5. **Campaigns (`/campaigns`)** — Draft-first campaign creation, start/pause/resume lifecycle, budgets, daily limits.
6. **Approval Center (`/approvals`)** — Mandatory human approval gate, editable drafts, compliance checks, SHA-256 immutable content hash verification.
7. **Communication Hub (`/inbox`)** — Three-column inbox, reply classification, immediate unsubscribe/complaint suppression, safe draft suggestions.
8. **CRM (`/crm`)** — Opportunities pipeline, stage transitions, sales tasks, scheduled meetings.
9. **AI Studio (`/agents`)** — Execution traces with per-node timings, tokens, and controlled versioned prompts.
10. **Analytics (`/analytics`)** — Qualification rates, campaign budgets, provider usage log.
11. **Integrations (`/settings`)** — Provider registry status and enforced suppression list.
12. **System Monitor (`/monitor`)** — API health, queue depth, system events, immutable audit logs.

## Quickstart (Local Development)

### 1. Backend API (port 8000)

```powershell
# Using the installed uv virtual environment
.venv\Scripts\uvicorn.exe main:app --app-dir apps/api/src --reload --host 0.0.0.0 --port 8000
```

Interactive OpenAPI docs: `http://localhost:8000/docs`

### 2. Frontend Web App (port 3000)

```powershell
npm --prefix apps/web run dev
```

Open `http://localhost:3000` and sign in with the local seed account:
- **Email:** `admin@akainnovations.in`
- **Password:** `AdminChangeMe123!`

*(Override via `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` in `.env` before deploying to staging/production.)*

## Testing & Verification

```powershell
# Backend tests (auth, RBAC, dedup, SSRF, auditor, scoring, approvals, webhooks)
.venv\Scripts\pytest.exe apps/api/tests -v

# Frontend production build & type-check
npm --prefix apps/web run build
```

## Docker Compose Deployment (PostgreSQL + Redis)

```bash
cp .env.example .env
docker compose up --build -d
```

## Safety & Governance Built In

- **100% approval gate:** `OutboundPolicyService` refuses to send any initial outreach without an `approved` record matching the live SHA-256 content hash.
- **Duplicate delivery prevention:** Already-sent messages return HTTP `409 Conflict`.
- **SSRF protection:** Website Auditor blocks loopback, private, link-local, metadata hostnames, and non-HTTP(S) schemes.
- **Webhook security & idempotency:** HMAC-SHA256 signature verification and `(provider, external_event_id)` deduplication.
- **Deterministic opt-out enforcement:** Unsubscribe and complaint replies immediately suppress contacts and cancel pending queued messages.
