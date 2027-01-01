# Connecting AKA-Innovations Public Website to AKA Growth Engine

Your public website (`C:\Users\YOGA\Documents\GitHub\AKA-Innovations\aka-innovations`) keeps serving all marketing pages, School ERP suites, blog, and CMS untouched. To send all website inquiries and first-party analytics straight into the unified **AKA Growth Engine**, configure these two environment variables and add the forwarding calls below.

## 1. Environment Variables

In **AKA Growth Engine** (`.env`):
```env
PUBLIC_INTAKE_API_KEY=your-shared-secret-key
ANALYTICS_PROVIDER=internal
```

In **AKA-Innovations** (`.env` / hosting secrets):
```env
GROWTH_ENGINE_URL=https://growth.akainnovations.in/api/v1
GROWTH_ENGINE_INTAKE_KEY=your-shared-secret-key
```

## 2. Forward Contact Inquiries (`src/app/api/contact/route.ts`)

After validating the contact form payload, forward it to Growth Engine:

```ts
await fetch(`${process.env.GROWTH_ENGINE_URL}/public/inquiries`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    "X-Intake-Key": process.env.GROWTH_ENGINE_INTAKE_KEY || "",
  },
  body: JSON.stringify(body),
});
```

## 3. Forward Analytics Events (`src/app/api/track/route.ts`)

Forward non-admin telemetry events directly to Growth Engine (same payload & 10-minute server-side deduplication):

```ts
await fetch(`${process.env.GROWTH_ENGINE_URL}/public/track`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
```

## 4. Historical Data Migration (Optional One-Time Run)

```powershell
.venv\Scripts\python.exe scripts\migrate_from_aka_innovations.py `
  --source-url "postgresql://USER:PASS@HOST:5432/aka_innovations" `
  --target-url "postgresql+psycopg://USER:PASS@HOST:5432/aka_growth_engine" `
  --dry-run
```

Remove `--dry-run` once you verify the printed row counts.
