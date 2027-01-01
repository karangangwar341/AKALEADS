import React from "react";
import { Minus, TrendingDown, TrendingUp } from "lucide-react";

const TONES: Record<string, string> = {
  active: "bg-emerald-50 text-emerald-700 border-emerald-200",
  approved: "bg-emerald-50 text-emerald-700 border-emerald-200",
  available: "bg-emerald-50 text-emerald-700 border-emerald-200",
  completed: "bg-emerald-50 text-emerald-700 border-emerald-200",
  configured: "bg-emerald-50 text-emerald-700 border-emerald-200",
  won: "bg-emerald-50 text-emerald-700 border-emerald-200",
  healthy: "bg-emerald-50 text-emerald-700 border-emerald-200",
  interested: "bg-emerald-50 text-emerald-700 border-emerald-200",
  qualified: "bg-teal-50 text-teal-700 border-teal-200",
  opportunity: "bg-teal-50 text-teal-700 border-teal-200",
  engaged: "bg-blue-50 text-blue-700 border-blue-200",
  contacted: "bg-blue-50 text-blue-700 border-blue-200",
  sent: "bg-blue-50 text-blue-700 border-blue-200",
  pending: "bg-amber-50 text-amber-700 border-amber-200",
  waiting_approval: "bg-amber-50 text-amber-700 border-amber-200",
  ready_for_review: "bg-amber-50 text-amber-700 border-amber-200",
  pricing_question: "bg-amber-50 text-amber-700 border-amber-200",
  medium: "bg-amber-50 text-amber-700 border-amber-200",
  paused: "bg-amber-50 text-amber-700 border-amber-200",
  high: "bg-red-50 text-red-700 border-red-200",
  rejected: "bg-red-50 text-red-700 border-red-200",
  failed: "bg-red-50 text-red-700 border-red-200",
  suppressed: "bg-red-50 text-red-700 border-red-200",
  unsubscribe: "bg-red-50 text-red-700 border-red-200",
  complaint: "bg-red-50 text-red-700 border-red-200",
  lost: "bg-slate-100 text-slate-600 border-slate-200",
  draft: "bg-slate-100 text-slate-600 border-slate-200",
  discovered: "bg-slate-100 text-slate-600 border-slate-200",
  not_configured: "bg-slate-100 text-slate-500 border-slate-200",
};

export function StatusBadge({ value }: { value: string | null | undefined }) {
  const key = (value || "unknown").toLowerCase();
  const cls = TONES[key] || "bg-slate-100 text-slate-700 border-slate-200";
  const label = key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold tracking-wide whitespace-nowrap ${cls}`}
    >
      {label}
    </span>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-6">
      <div>
        <h1 className="text-2xl sm:text-3xl font-bold text-foreground tracking-tight leading-tight">
          {title}
        </h1>
        {description && (
          <p className="text-sm text-muted font-medium mt-1">{description}</p>
        )}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </div>
  );
}

export function KPICard({
  label,
  value,
  hint,
  icon: Icon,
  trend,
  trendType,
}: {
  label: string;
  value: string | number;
  hint?: string;
  icon?: React.ComponentType<{ size?: number; strokeWidth?: number; className?: string }>;
  trend?: number;
  trendType?: "up" | "down" | "neutral";
}) {
  const RenderIcon = Icon || Minus;
  return (
    <div className="erp-card overflow-hidden group hover:border-primary/30 transition-all duration-500 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <p className="text-[10px] font-bold uppercase tracking-widest text-muted/70 group-hover:text-primary/80 transition-colors truncate">
            {label}
          </p>
          <h3 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground tabular-nums">
            {value}
          </h3>
          {hint && (
            <p className="text-[11px] font-medium text-muted pt-1 truncate">{hint}</p>
          )}
          {trend !== undefined && (
            <div className="flex items-center gap-1.5 pt-2">
              <div
                className={`flex items-center gap-0.5 px-2 py-0.5 rounded-md text-[9px] font-bold uppercase tracking-widest border ${
                  trendType === "up"
                    ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/20"
                    : trendType === "down"
                    ? "bg-rose-500/10 text-rose-600 border-rose-500/20"
                    : "bg-slate-100 text-muted border-border"
                }`}
              >
                {trendType === "up" && <TrendingUp size={10} strokeWidth={3} />}
                {trendType === "down" && <TrendingDown size={10} strokeWidth={3} />}
                {trend > 0 ? `+${trend}%` : `${trend}%`}
              </div>
              <span className="text-[9px] font-bold uppercase tracking-widest text-muted/50">
                vs period
              </span>
            </div>
          )}
        </div>
        <div className="w-11 h-11 rounded-2xl bg-primary/5 border border-primary/15 flex items-center justify-center shrink-0 group-hover:bg-primary/10 group-hover:border-primary/25 transition-all text-primary">
          <RenderIcon size={20} strokeWidth={2.2} className="group-hover:scale-110 transition-transform" />
        </div>
      </div>
    </div>
  );
}
