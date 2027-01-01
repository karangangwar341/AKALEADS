"use client";

import { useEffect, useState } from "react";
import { apiFetch, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function SettingsPage() {
  const [providers, setProviders] = useState<any[]>([]);
  const [suppressions, setSuppressions] = useState<any[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [msg, setMsg] = useState("");

  const load = (includeAll = showAll) =>
    Promise.all([
      apiFetch<any[]>(`/integrations${includeAll ? "?show_all=true" : ""}`),
      apiFetch<any[]>("/suppression"),
    ])
      .then(([p, s]) => { setProviders(p); setSuppressions(s); })
      .catch(() => {});

  useEffect(() => { load(showAll); }, [showAll]);

  const addSuppress = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newEmail.trim()) return;
    setMsg("");
    try {
      const res = await apiFetch<any>("/suppression", {
        method: "POST",
        body: JSON.stringify({ email: newEmail.trim(), reason: "manual_suppression" }),
      });
      setNewEmail("");
      setMsg(`Suppressed ${res.email}. Cancelled ${res.cancelled_messages ?? 0} pending outbound message(s).`);
      await load();
    } catch (err: any) {
      setMsg(err.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="Integrations & Compliance"
        description="Active providers and enforced opt-out suppression registry."
        actions={
          <button
            type="button"
            onClick={() => setShowAll((prev) => !prev)}
            className="btn-secondary text-xs py-1.5"
          >
            {showAll ? "Show Active Only" : "Show All Providers"}
          </button>
        }
      />

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 mb-5">
        {providers.map((p) => (
          <div key={p.id} className="card p-4">
            <div className="flex items-start justify-between gap-2 mb-2">
              <div className="text-xs font-medium uppercase text-slate-500">{formatLabel(p.category)}</div>
              <StatusBadge value={p.status} />
            </div>
            <div className="text-sm font-semibold text-slate-900">{p.display_name}</div>
            <div className="text-[11px] font-mono text-slate-500 mt-1">{p.provider_name}</div>
          </div>
        ))}
      </div>

      <div className="card overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div className="text-sm font-semibold text-slate-900">Suppression List (100% Enforced)</div>
          <form onSubmit={addSuppress} className="flex gap-2">
            <input className="input py-1.5 text-xs w-80 max-w-full" placeholder="email@domain.com or *@domain.com" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />
            <button type="submit" className="btn-secondary text-xs py-1.5">Suppress</button>
          </form>
        </div>
        {msg && <div className="px-4 py-2 bg-brand-50 text-xs text-brand-800 border-b border-teal-100">{msg}</div>}
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
            <tr><th className="px-4 py-2.5">Email</th><th className="px-4 py-2.5">Reason</th><th className="px-4 py-2.5">Source</th><th className="px-4 py-2.5">Recorded</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {suppressions.map((s) => (
              <tr key={s.id}>
                <td className="px-4 py-2.5 font-mono text-xs text-slate-800">{s.email}</td>
                <td className="px-4 py-2.5"><StatusBadge value={s.reason} /></td>
                <td className="px-4 py-2.5 text-slate-600 text-xs">{s.source}</td>
                <td className="px-4 py-2.5 text-slate-500 text-xs">{new Date(s.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
