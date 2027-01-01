"use client";

export function BarList({
  items,
  emptyLabel = "No data yet.",
}: {
  items: { label: string; count: number }[];
  emptyLabel?: string;
}) {
  if (!items || items.length === 0) {
    return <p className="text-xs text-slate-500">{emptyLabel}</p>;
  }
  const max = Math.max(1, ...items.map((i) => i.count));
  return (
    <ul className="space-y-2.5">
      {items.map((item) => (
        <li key={item.label}>
          <div className="mb-1 flex items-center justify-between gap-3 text-xs">
            <span className="truncate text-slate-700 font-medium">{item.label}</span>
            <span className="tabular-nums font-semibold text-slate-900">{item.count}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-100">
            <div
              className="h-full rounded-full bg-brand-700 transition-all"
              style={{ width: `${Math.max(4, Math.round((item.count / max) * 100))}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Sparkline({ data }: { data: { date: string; count: number }[] }) {
  if (!data || data.length === 0) {
    return <p className="text-xs text-slate-500">No traffic recorded in this window.</p>;
  }
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <div className="flex h-36 items-end gap-1.5">
      {data.map((d) => {
        const pct = Math.max(4, Math.round((d.count / max) * 100));
        return (
          <div key={d.date} className="group flex flex-1 flex-col items-center gap-1 h-full justify-end">
            <div className="opacity-0 group-hover:opacity-100 text-[10px] font-semibold text-brand-700 tabular-nums transition-opacity">
              {d.count}
            </div>
            <div
              className="w-full rounded-t bg-brand-700/80 group-hover:bg-brand-700 transition-colors min-h-[4px]"
              style={{ height: `${pct}%` }}
              title={`${d.date}: ${d.count} views`}
            />
          </div>
        );
      })}
    </div>
  );
}
