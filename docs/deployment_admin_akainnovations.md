# Deployment Guide — `https://admin.akainnovations.com`

This guide deploys **AKA Growth Engine** (Next.js 15 frontend + FastAPI backend + LangGraph `PostgresSaver` + Celery Worker + Celery Beat + Redis + Caddy automatic HTTPS) on a single origin at **`https://admin.akainnovations.com`**.

> Serving both the frontend (`/*`) and API (`/api/*`) through Caddy on the **same origin** makes `httpOnly; Secure; SameSite=Lax` auth cookies work cleanly with zero CORS issues.

---

## 1. Provision a VPS
Recommended minimum specs (needed for headless Chromium / Crawl4AI):
- **OS:** Ubuntu 24.04 LTS
- **CPU / RAM / Disk:** 2 vCPU, **4 GB RAM** (plus 2 GB swap recommended), 40 GB SSD
- **Firewall (UFW):** allow only `22` (SSH), `80` (HTTP), and `443` (HTTPS). Keep Redis and Postgres private.

```bash
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Install Docker & Docker Compose:
```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
# log out and back in so the docker group takes effect
```

Add a 2 GB swap file (prevents OOM during concurrent Crawl4AI renders):
```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

---

## 2. Point DNS in Squarespace Domains (`akainnovations.com`)
1. Open **https://domains.squarespace.com** → **`akainnovations.com` → DNS → DNS Settings**.
2. Under **Custom records → Add record**:
   - **Type:** `A`
   - **Host:** `admin`
   - **Data:** `<YOUR_VPS_PUBLIC_IP>`
   - **TTL:** `3600` (or default)
3. **Do NOT modify** your root `@` records (keeps Google Workspace Gmail untouched) or your `mail` records (keeps Resend sending/receiving verified).

Verify propagation from your terminal:
```bash
nslookup admin.akainnovations.com
```

---

## 3. Clone Repository & Create Production `.env`
```bash
git clone https://github.com/karangangwar341/AKALEADS.git
cd AKALEADS
```

Create `.env` on the VPS (never commit `.env` to Git):
```bash
nano .env
```

Paste and fill in real values:
```env
# ── Runtime ──────────────────────────────────────────────────────────────────
APP_ENV=production
APP_NAME="AKA Growth Engine"
API_PREFIX=/api/v1
NEXT_PUBLIC_API_URL=https://admin.akainnovations.com/api/v1
CORS_ORIGINS=https://admin.akainnovations.com

# Strong random secrets (generate each with: openssl rand -hex 32)
SECRET_KEY=<64-char-random-hex>
EMAIL_WEBHOOK_SECRET=<64-char-random-hex>
PUBLIC_INTAKE_API_KEY=<64-char-random-hex>

# Auth cookie hardening (auto-secure in production)
AUTH_COOKIE_NAME=aka_access_token
AUTH_COOKIE_SECURE=true

# Admin seeding (set AUTO_SEED=false after first owner account exists)
AUTO_SEED=false
SEED_ADMIN_EMAIL=admin@akainnovations.com
SEED_ADMIN_PASSWORD=<strong-unique-password>

# ── Database (Neon PostgreSQL with rotated password!) ───────────────────────
DATABASE_URL=postgresql+psycopg://<user>:<ROTATED_PASSWORD>@<neon-pooler-host>/neondb?sslmode=require&channel_binding=require

# ── Redis & Celery (24/7 autonomous workers inside Docker) ──────────────────
REDIS_URL=redis://redis:6379/0
CELERY_BROKER_URL=redis://redis:6379/0

# ── AI Providers ─────────────────────────────────────────────────────────────
DEFAULT_AI_PROVIDER=openai
OPENAI_API_KEY=<your-openai-key>
OPENAI_MODEL=gpt-4o-mini
AI_ENABLE_LLM_OUTREACH=true
AI_ENABLE_LLM_REPLY_FALLBACK=true

# ── Discovery & Crawling ─────────────────────────────────────────────────────
EXA_API_KEY=<your-exa-key>
APIFY_API_KEY=<your-apify-key>
APIFY_GOOGLE_MAPS_ACTOR=compass/crawler-google-places
SEARCH_ENABLE_DDGS=true
GOOGLE_PLACES_API_KEY=
PAGESPEED_API_KEY=
CRAWL_USE_BROWSER_FALLBACK=true
CRAWL_TIMEOUT_SECONDS=12
CRAWL_BROWSER_TIMEOUT_MS=20000

# ── Email (Resend verified domain: mail.akainnovations.com) ──────────────────
EMAIL_PROVIDER=resend
EMAIL_FROM_ADDRESS=outreach@mail.akainnovations.com
RESEND_API_KEY=<your-resend-key>
RESEND_WEBHOOK_SECRET=<whsec_from_step_5_below>
OUTBOUND_ENFORCE_QUIET_HOURS=true
OUTBOUND_START_HOUR_IST=9
OUTBOUND_END_HOUR_IST=20
```

> [!IMPORTANT]
> **Rotate your Neon password first!** Because a Neon connection string was pasted during development, reset the password in Neon Console → Roles before putting it into production `.env`.

> [!NOTE]
> The FastAPI backend **fails closed** at startup in `APP_ENV=production` if `SECRET_KEY` (<32 chars), `EMAIL_WEBHOOK_SECRET`, or `PUBLIC_INTAKE_API_KEY` are missing/default, or if `CORS_ORIGINS` contains `*`.

---

## 4. Build, Migrate & Launch (24/7 Stack)
```bash
# Build images (including Chromium for Crawl4AI in the worker) and start everything
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

# Run database migrations against Neon PostgreSQL
docker compose exec api alembic upgrade head

# Check health of all containers
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
```

If this is a brand-new empty DB and you need your initial owner user, run the seed **once** with `AUTO_SEED=true` (or insert your owner account via Python), then immediately change the password and keep `AUTO_SEED=false`.

Verify live HTTPS endpoints:
```bash
curl -fsS https://admin.akainnovations.com/api/v1/health/ready
curl -I https://admin.akainnovations.com/login
```

---

## 5. Wire Resend Live Webhooks (Replies, Bounces & Delivery)
1. Go to **Resend → Webhooks → Add Webhook**.
2. **Endpoint URL:**
   ```text
   https://admin.akainnovations.com/api/v1/webhooks/email/resend
   ```
3. **Events to subscribe:**
   - `email.delivered`
   - `email.bounced` *(hard bounces auto-suppress & cancel pending sends)*
   - `email.complained` *(auto-suppresses & closes thread)*
   - `email.received` *(attaches reply to `/inbox`, classifies sentiment, enforces opt-out, unlocks Sales Qualifier)*
4. Copy the **`whsec_...`** signing secret → paste into `RESEND_WEBHOOK_SECRET` in `.env` → restart API:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.prod.yml restart api
   ```

---

## 6. Connect `AKA-Innovations` Marketing Website (Inbound Leads & Analytics)
In your `AKA-Innovations` Vercel / hosting environment variables, set:
- `GROWTH_ENGINE_URL=https://admin.akainnovations.com`
- `GROWTH_ENGINE_API_KEY=<exact-same-value-as-PUBLIC_INTAKE_API_KEY>` *(check exact env var name in `src/lib/growth-engine.ts`)*

*(Optional)* Migrate historical leads once from your old database:
```bash
docker compose exec api python scripts/migrate_from_aka_innovations.py
```

---

## 7. Verify Everything Is Self-Running
1. Sign in at **`https://admin.akainnovations.com`**.
2. **Settings (`/settings`):** confirm `OpenAI`, `Exa`, `Apify`, `Resend`, `OpenStreetMap`, `DuckDuckGo`, and `Crawl4AI` show active.
3. **AI Studio (`/agents`):** confirm `engine: langgraph`, `checkpointer: postgres_saver`, and both workflows (`prospect_intelligence_pipeline` + `multi_provider_discovery_orchestrator`) are visible.
4. **System Monitor (`/monitor`):** confirm `worker_mode: celery_redis`.
5. **Logs check:**
   ```bash
   docker compose logs --tail=50 api worker scheduler caddy
   ```
6. **End-to-end reply test:** send yourself 1 approved email → reply `"Interested, can we schedule a call?"` → verify it lands inside `/inbox` classified as `interested` → click **Qualify with AI** → reply `"unsubscribe"` from a test lead and verify immediate suppression.

---

## 8. Backups & Updates
- **Backups:** Enable automated backups/PITR in Neon Console, **and/or** schedule `infrastructure/backup/backup_postgres.sh` via cron daily (`0 3 * * *`) with encrypted offsite storage — run one restore test before scaling outreach.
- **Deploying future updates:**
  ```bash
  git pull origin main
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
  docker compose exec api alembic upgrade head
  ```
- **Checking Celery worker queues & beat schedule:**
  - `publish_pending_outbox_events`: every 30s
  - `process_active_campaigns_task`: every 30 min
  - `queue_followups_task`: every 1 hour *(queues to Approval Center; never auto-sends)*
  - `autonomous_growth_cycle_task`: every 2 hours *(multi-provider LangGraph discovery → dedupe → assign → Crawl4AI/ddgs/OpenAI pipeline → pauses at human approval)*
