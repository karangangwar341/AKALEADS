"use client";

import { useEffect, useState } from "react";
import { Clock } from "lucide-react";

const ACTIONS_URL =
  "https://github.com/karangangwar341/AKALEADS/actions/workflows/autonomous-cycle.yml";

// Computes the next scheduled UTC slot matching `.github/workflows/autonomous-cycle.yml`
// (cron: "17 */4 * * *" -> 00:17, 04:17, 08:17, 12:17, 16:17, 20:17 UTC).
function getNextCycleTimestamp(nowMs: number): number {
  const d = new Date(nowMs);
  const slotHour = Math.floor(d.getUTCHours() / 4) * 4;
  const candidate = Date.UTC(
    d.getUTCFullYear(),
    d.getUTCMonth(),
    d.getUTCDate(),
    slotHour,
    17,
    0,
    0
  );
  if (candidate > nowMs) return candidate;
  return Date.UTC(
    d.getUTCFullYear(),
    d.getUTCMonth(),
    d.getUTCDate(),
    slotHour + 4,
    17,
    0,
    0
  );
}

function formatRemaining(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}h ${pad(m)}m ${pad(s)}s` : `${pad(m)}m ${pad(s)}s`;
}

export function NextCycleTimer() {
  const [now, setNow] = useState<number | null>(null);

  useEffect(() => {
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  if (now === null) {
    return (
      <div
        className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-card/80 px-2.5 py-1.5 text-[11px] font-medium text-muted"
        aria-hidden="true"
      >
        <Clock size={13} className="text-emerald-500 shrink-0" />
        <span className="hidden sm:inline tabular-nums">--h --m</span>
      </div>
    );
  }

  const nextMs = getNextCycleTimestamp(now);
  const remainingMs = nextMs - now;
  const nextLocal = new Date(nextMs).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  const isSoon = remainingMs <= 10 * 60 * 1000;

  return (
    <a
      href={ACTIONS_URL}
      target="_blank"
      rel="noopener noreferrer"
      title={`Next GitHub Actions autonomous cycle at ${nextLocal} local time (cron: 17 */4 * * * UTC). Click to view runs or trigger manually.`}
      className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[11px] font-semibold transition-colors ${
        isSoon
          ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
          : "border-border bg-card/80 text-foreground hover:border-primary/40 hover:text-primary"
      }`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full shrink-0 ${
          isSoon ? "bg-emerald-500 animate-pulse" : "bg-emerald-500/70"
        }`}
      />
      <Clock size={13} className="text-emerald-500 shrink-0" />
      <span className="hidden md:inline text-muted font-medium">Next run</span>
      <span className="tabular-nums tracking-tight">{formatRemaining(remainingMs)}</span>
    </a>
  );
}
