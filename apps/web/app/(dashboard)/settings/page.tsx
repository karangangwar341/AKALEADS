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
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwMsg, setPwMsg] = useState("");
  const [pwBusy, setPwBusy] = useState(false);

  const changePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwMsg("");
    setPwBusy(true);
    try {
      const res = await apiFetch<any>("/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setPwMsg(`Password updated securely. Revoked ${res.revoked_sessions} previous session(s).`);
    } catch (err: any) {
      setPwMsg(err.message);
    } finally {
      setPwBusy(false);
    }
  };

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

      <div className="card p-4 mt-5">
        <h2 className="text-sm font-semibold text-slate-900 mb-1">Account Security — Change Password</h2>
        <p className="text-xs text-slate-500 mb-3">
          Minimum 12 characters. Changing your password immediately revokes all other active sessions.
        </p>
        <form onSubmit={changePassword} className="grid grid-cols-1 md:grid-cols-3 gap-2.5 items-end">
          <div>
            <label className="label" htmlFor="cur-pw">Current password</label>
            <input
              id="cur-pw"
              type="password"
              autoComplete="current-password"
              className="input text-xs py-1.5"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="new-pw">New password (12+ chars)</label>
            <input
              id="new-pw"
              type="password"
              autoComplete="new-password"
              minLength={12}
              className="input text-xs py-1.5"
              required
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </div>
          <button type="submit" disabled={pwBusy} className="btn-primary text-xs py-2">
            {pwBusy ? "Updating..." : "Update Password"}
          </button>
        </form>
        {pwMsg && <div className="mt-2.5 text-xs font-medium text-brand-800">{pwMsg}</div>}
      </div>
    </div>
  );
}
