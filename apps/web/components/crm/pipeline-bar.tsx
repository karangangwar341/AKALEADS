"use client";

const STAGES: { key: string; label: string; color: string }[] = [
  { key: "discovered", label: "Discovered", color: "bg-slate-400" },
  { key: "researching", label: "Researching", color: "bg-sky-500" },
  { key: "qualified", label: "Qualified", color: "bg-teal-600" },
  { key: "ready_for_review", label: "Review", color: "bg-amber-500" },
  { key: "approved", label: "Approved", color: "bg-emerald-500" },
  { key: "contacted", label: "Contacted", color: "bg-blue-500" },
  { key: "engaged", label: "Engaged", color: "bg-indigo-500" },
  { key: "opportunity", label: "Opportunity", color: "bg-brand-700" },
  { key: "won", label: "Won", color: "bg-emerald-700" },
  { key: "lost", label: "Lost", color: "bg-rose-400" },
];

export function PipelineBar({ byStatus }: { byStatus: Record<string, number> }) {
  const entries = STAGES.map((s) => ({ ...s, count: byStatus[s.key] || 0 })).filter((s) => s.count > 0);
  const total = entries.reduce((acc, s) => acc + s.count, 0);
  if (total === 0) {
    return <p className="text-xs text-slate-500">No leads in pipeline yet.</p>;
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between text-xs">
        <span className="font-semibold uppercase tracking-wider text-slate-500">Unified Pipeline Distribution</span>
        <span className="font-medium text-slate-700 tabular-nums">{total} total leads</span>
      </div>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
        {entries.map((s) => (
          <div
            key={s.key}
            className={`${s.color} h-full transition-all`}
            style={{ width: `${(s.count / total) * 100}%` }}
            title={`${s.label}: ${s.count}`}
          />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs">
        {entries.map((s) => (
          <div key={s.key} className="flex items-center gap-1.5">
            <span className={`h-2.5 w-2.5 rounded-full ${s.color}`} />
            <span className="text-slate-600">{s.label}</span>
            <span className="font-semibold text-slate-900 tabular-nums">{s.count}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
