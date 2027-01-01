# AKA Growth Engine — Controlled Production Pilot Checklist (Lucknow)

## Pre-Launch Verification
- [ ] Replace `SECRET_KEY`, `EMAIL_WEBHOOK_SECRET`, and `SEED_ADMIN_PASSWORD` in production `.env`.
- [ ] Confirm PostgreSQL (`pgvector/pgvector:pg17`) and Redis are NOT exposed on public ports.
- [ ] Configure Caddy TLS (`infrastructure/caddy/Caddyfile`) with production domain.
- [ ] Run `alembic upgrade head` against production PostgreSQL.
- [ ] Configure encrypted daily PostgreSQL backups (`infrastructure/backup/backup_postgres.sh`) and verify one test restore.
- [ ] Verify `GET /api/v1/health/live` and `GET /api/v1/health/ready` return `200`.

## Provider & Compliance Checks
- [ ] Configure approved `RESEND_API_KEY` (or keep `EMAIL_PROVIDER=console` during dry runs).
- [ ] Confirm SPF, DKIM, and DMARC records on the sending domain.
- [ ] Set `OUTBOUND_ENFORCE_QUIET_HOURS=true` (`09:00–20:00 IST`).
- [ ] Run `python -m ai.evaluators.runner` and confirm `critical_optout_recall == 1.0`.
- [ ] Document DPDP Act notice, data retention, and suppression workflow.

## Pilot Execution (Target: First 20–100 Lucknow Clinics)
- [ ] Create one draft campaign (`Lucknow Doctors & Clinics Pilot`) with conservative `daily_limit` (10–15).
- [ ] Discover businesses via OpenStreetMap / Google Places / verified CSV import.
- [ ] Manually verify sample records and run `Run Full Pipeline` to generate evidence-backed audits.
- [ ] Review **100%** of initial outreach drafts in **Approval Center** before approving.
- [ ] Monitor replies, unsubscribes, and system logs daily via **Inbox** and **System Monitor**.
