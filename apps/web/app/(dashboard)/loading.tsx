export default function DashboardLoading() {
  return (
    <div className="space-y-5 animate-pulse">
      <div className="flex items-center justify-between gap-4">
        <div className="space-y-2">
          <div className="h-7 w-44 rounded-lg bg-slate-200/80" />
          <div className="h-3.5 w-72 rounded bg-slate-200/60" />
        </div>
        <div className="h-9 w-28 rounded-lg bg-slate-200/70" />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {[...Array(6)].map((_, i) => (
          <div key={i} className="card p-5 h-24 bg-slate-100/70" />
        ))}
      </div>
      <div className="card h-64 bg-slate-100/60" />
    </div>
  );
}
