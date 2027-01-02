"use client";

import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { apiFetch, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { CompanyBrainCard } from "@/components/settings/company-brain-card";

export default function SettingsPage() {
  const [providers, setProviders] = useState<any[]>([]);
  const [suppressions, setSuppressions] = useState<any[]>([]);
  const [team, setTeam] = useState<any[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [msg, setMsg] = useState("");
  const [ws, setWs] = useState({
    booking_url: "",
    sender_name: "AKA Innovations",
    email_signature: "Best regards,\nAKA Innovations",
    default_daily_limit: 15,
    discovery_per_cycle: 10,
    max_total_leads_per_campaign: 200,
    auto_send_enabled: false,
    auto_send_min_score: 75,
    auto_send_daily_cap: 10,
    auto_sent_today: 0,
    apply_to_existing_campaigns: false,
  });
  const [wsMsg, setWsMsg] = useState("");
  const [invite, setInvite] = useState({ full_name: "", email: "", role: "sales", password: "" });
  const [inviteMsg, setInviteMsg] = useState("");
  const [cycleMsg, setCycleMsg] = useState("");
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
      apiFetch<any>("/settings/workspace").catch(() => null),
      apiFetch<any[]>("/users").catch(() => []),
    ])
      .then(([p, s, w, u]) => {
        setProviders(p);
        setSuppressions(s);
        if (w) {
          setWs({
            booking_url: w.booking_url || "",
            sender_name: w.sender_name || "AKA Innovations",
            email_signature: w.email_signature || "Best regards,\nAKA Innovations",
            default_daily_limit: Number(w.default_daily_limit ?? 15),
            discovery_per_cycle: Number(w.discovery_per_cycle ?? 10),
            max_total_leads_per_campaign: Number(w.max_total_leads_per_campaign ?? 200),
            auto_send_enabled: Boolean(w.auto_send_enabled),
            auto_send_min_score: Number(w.auto_send_min_score ?? 75),
            auto_send_daily_cap: Number(w.auto_send_daily_cap ?? 10),
            auto_sent_today: Number(w.auto_sent_today ?? 0),
            apply_to_existing_campaigns: false,
          });
        }
        setTeam(u || []);
      })
      .catch(() => {});

  useEffect(() => { load(showAll); }, [showAll]);

  const saveWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    setWsMsg("");
    try {
      const res = await apiFetch<any>("/settings/workspace", { method: "PUT", body: JSON.stringify(ws) });
      setWs((cur) => ({ ...cur, apply_to_existing_campaigns: false }));
      setWsMsg(
        res?.campaigns_updated
          ? `Saved! Applied daily limit (${res.default_daily_limit}) to ${res.campaigns_updated} existing campaign(s).`
          : "Workspace preferences and daily limits saved."
      );
    } catch (err: any) {
      setWsMsg(err.message);
    }
  };

  const inviteMember = async (e: React.FormEvent) => {
    e.preventDefault();
    setInviteMsg("");
    try {
      await apiFetch("/users", { method: "POST", body: JSON.stringify(invite) });
      setInvite({ full_name: "", email: "", role: "sales", password: "" });
      setInviteMsg("Team member created.");
      await load();
    } catch (err: any) {
      setInviteMsg(err.message);
    }
  };

  const changeRole = async (u: any, role: string) => {
    setInviteMsg("");
    try {
      await apiFetch(`/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ role }) });
      setInviteMsg(`Updated role for ${u.full_name} to ${role}.`);
      await load();
    } catch (err: any) {
      setInviteMsg(err.message);
    }
  };

  const removeSuppress = async (id: string) => {
    setMsg("");
    try {
      await apiFetch(`/suppression/${id}`, { method: "DELETE" });
      setMsg("Removed entry from suppression list.");
      await load();
    } catch (err: any) {
      setMsg(err.message);
    }
  };

  const toggleMember = async (u: any) => {
    setInviteMsg("");
    try {
      await apiFetch(`/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !u.is_active }) });
      await load();
    } catch (err: any) {
      setInviteMsg(err.message);
    }
  };

  const triggerCycle = async () => {
    setCycleMsg("");
    try {
      const res = await apiFetch<any>("/system/trigger-cycle", { method: "POST" });
      setCycleMsg(
        res.dispatched
          ? "Autonomous GitHub Actions growth cycle dispatched!"
          : `${res.reason || "Could not dispatch automatically."} Open GitHub Actions: ${res.workflow_url}`
      );
    } catch (err: any) {
      setCycleMsg(err.message);
    }
  };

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
    <div className="space-y-5">
      <PageHeader
        title="Integrations & Settings"
        description="Active providers, workspace booking/sender preferences, team roles, and opt-out suppression registry."
        actions={
          <div className="flex gap-2">
            <button type="button" onClick={triggerCycle} className="btn-primary text-xs py-1.5">
              <Play className="h-3.5 w-3.5" /> Run Cycle Now
            </button>
            <button type="button" onClick={() => setShowAll((prev) => !prev)} className="btn-secondary text-xs py-1.5">
              {showAll ? "Show Active Only" : "Show All Providers"}
            </button>
          </div>
        }
      />

      {cycleMsg && <div className="rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{cycleMsg}</div>}

      <CompanyBrainCard />

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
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

      {/* Workspace, Daily Limits & Discovery Caps */}
      <form onSubmit={saveWorkspace} className="card p-4 space-y-4">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Daily Limits, Discovery Caps & Sender Preferences</h2>
          <p className="text-xs text-slate-500">
            Control how many prospects the autonomous 4-hour cycle discovers and processes per campaign, plus your booking link and sender identity.
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 space-y-3">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label htmlFor="ws-daily-limit" className="label">Default Daily Limit (per campaign)</label>
              <input
                id="ws-daily-limit"
                className="input text-xs tabular-nums"
                type="number"
                min={1}
                max={500}
                value={ws.default_daily_limit}
                onChange={(e) => setWs({ ...ws, default_daily_limit: Number(e.target.value) })}
              />
              <p className="text-[11px] text-slate-500 mt-1">Max leads audited &amp; drafted per campaign per day.</p>
            </div>
            <div>
              <label htmlFor="ws-discovery-cap" className="label">New Prospects / Cycle</label>
              <input
                id="ws-discovery-cap"
                className="input text-xs tabular-nums"
                type="number"
                min={1}
                max={50}
                value={ws.discovery_per_cycle}
                onChange={(e) => setWs({ ...ws, discovery_per_cycle: Number(e.target.value) })}
              />
              <p className="text-[11px] text-slate-500 mt-1">Fresh prospects discovered when queue runs low.</p>
            </div>
            <div>
              <label htmlFor="ws-total-cap" className="label">Max Total Leads / Campaign</label>
              <input
                id="ws-total-cap"
                className="input text-xs tabular-nums"
                type="number"
                min={10}
                max={5000}
                value={ws.max_total_leads_per_campaign}
                onChange={(e) => setWs({ ...ws, max_total_leads_per_campaign: Number(e.target.value) })}
              />
              <p className="text-[11px] text-slate-500 mt-1">Safety ceiling to prevent runaway API spend.</p>
            </div>
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-slate-300"
              checked={ws.apply_to_existing_campaigns}
              onChange={(e) => setWs({ ...ws, apply_to_existing_campaigns: e.target.checked })}
            />
            Apply this daily limit ({ws.default_daily_limit}/day) to all existing active, draft, and paused campaigns now
          </label>
        </div>

        {/* Autonomous Email Sending (Guarded Auto-Send) */}
        <div
          className={`rounded-lg border p-3.5 space-y-3 ${
            ws.auto_send_enabled ? "border-amber-300 bg-amber-50/70" : "border-slate-200 bg-slate-50/70"
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-800">
                Auto-Send Emails Without Approval (Checklist-Guarded)
              </h3>
              <p className="text-[11px] text-slate-600 mt-0.5">
                When enabled, email proposals that pass <strong>all 12 safety checks</strong> are sent automatically via Resend. Anything that fails even one check stays in Approval Center for manual review. WhatsApp proposals are never auto-sent.
              </p>
            </div>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                ws.auto_send_enabled
                  ? "bg-amber-100 text-amber-800 border-amber-300"
                  : "bg-emerald-50 text-emerald-700 border-emerald-200"
              }`}
            >
              {ws.auto_send_enabled ? "Auto-Send ON (Guarded)" : "Manual Approval Only"}
            </span>
          </div>

          <label className="inline-flex items-center gap-2.5 text-xs font-medium text-slate-800 cursor-pointer">
            <input
              type="checkbox"
              role="switch"
              aria-checked={ws.auto_send_enabled}
              className="h-4 w-4 rounded border-slate-300"
              checked={ws.auto_send_enabled}
              onChange={(e) => setWs({ ...ws, auto_send_enabled: e.target.checked })}
            />
            Enable automatic email sending when ALL safety checklist items pass
          </label>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label htmlFor="ws-auto-min-score" className="label">Min Opportunity Score (0–100)</label>
              <input
                id="ws-auto-min-score"
                className="input text-xs tabular-nums"
                type="number"
                min={0}
                max={100}
                value={ws.auto_send_min_score}
                onChange={(e) => setWs({ ...ws, auto_send_min_score: Number(e.target.value) })}
              />
            </div>
            <div>
              <label htmlFor="ws-auto-daily-cap" className="label">Max Auto-Sent Emails / Day</label>
              <input
                id="ws-auto-daily-cap"
                className="input text-xs tabular-nums"
                type="number"
                min={1}
                max={100}
                value={ws.auto_send_daily_cap}
                onChange={(e) => setWs({ ...ws, auto_send_daily_cap: Number(e.target.value) })}
              />
            </div>
            <div className="flex flex-col justify-end text-xs text-slate-600 pb-1">
              <span>Auto-sent today: <strong className="tabular-nums text-slate-900">{ws.auto_sent_today} / {ws.auto_send_daily_cap}</strong></span>
            </div>
          </div>

          <p className="text-[11px] text-slate-600">
            Required checklist: valid email (no WhatsApp) · suppression &amp; wildcard clear · zero placeholders · no markdown asterisks · opt-out (&apos;unsubscribe&apos;) present · score threshold met · quiet hours respected · global daily cap &amp; campaign limit ok · live Resend provider configured.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label htmlFor="ws-booking-url" className="label">Booking Link (Cal.com / Google Calendar)</label>
            <input id="ws-booking-url" className="input text-xs" placeholder="https://cal.com/aka-innovations/intro" value={ws.booking_url} onChange={(e) => setWs({ ...ws, booking_url: e.target.value })} />
          </div>
          <div>
            <label htmlFor="ws-sender-name" className="label">Default Sender Name</label>
            <input id="ws-sender-name" className="input text-xs" value={ws.sender_name} onChange={(e) => setWs({ ...ws, sender_name: e.target.value })} />
          </div>
          <div className="md:col-span-2">
            <label htmlFor="ws-signature" className="label">Default Email Signature</label>
            <textarea id="ws-signature" className="input text-xs min-h-[64px]" value={ws.email_signature} onChange={(e) => setWs({ ...ws, email_signature: e.target.value })} />
          </div>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs text-emerald-600">{wsMsg}</span>
          <button type="submit" className="btn-primary text-xs py-1.5 px-4">Save Limits &amp; Preferences</button>
        </div>
      </form>

      {/* Team Members & RBAC */}
      <div className="card p-4 space-y-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Team Members & Roles</h2>
          <p className="text-xs text-slate-500">Invite Sales, Reviewer, or Analyst collaborators with least-privilege access.</p>
        </div>
        <form onSubmit={inviteMember} className="grid grid-cols-1 md:grid-cols-5 gap-2.5 items-end">
          <div>
            <label className="label">Full name</label>
            <input className="input text-xs" required value={invite.full_name} onChange={(e) => setInvite({ ...invite, full_name: e.target.value })} />
          </div>
          <div>
            <label className="label">Work email</label>
            <input className="input text-xs" type="email" required value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
          </div>
          <div>
            <label className="label">Role</label>
            <CustomSelect
              compact
              value={invite.role}
              onChange={(val) => setInvite({ ...invite, role: val })}
              options={[
                { value: "sales", label: "Sales" },
                { value: "reviewer", label: "Reviewer" },
                { value: "analyst", label: "Analyst" },
                { value: "admin", label: "Admin" },
              ]}
            />
          </div>
          <div>
            <label className="label">Temp password (12+)</label>
            <input className="input text-xs" type="password" minLength={12} required value={invite.password} onChange={(e) => setInvite({ ...invite, password: e.target.value })} />
          </div>
          <button type="submit" className="btn-primary text-xs py-2">Add Member</button>
        </form>
        {inviteMsg && <div className="text-xs text-brand-800">{inviteMsg}</div>}
        <div className="overflow-x-auto border-t border-slate-100 pt-2">
          <table className="w-full text-xs text-left">
            <thead className="text-slate-500 uppercase">
              <tr><th className="py-2 pr-3">Name</th><th className="py-2 pr-3">Email</th><th className="py-2 pr-3">Role</th><th className="py-2 pr-3">Status</th><th className="py-2 text-right">Action</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {team.map((u) => (
                <tr key={u.id}>
                  <td className="py-2 pr-3 font-medium text-slate-900">{u.full_name}</td>
                  <td className="py-2 pr-3 font-mono text-slate-600">{u.email}</td>
                  <td className="py-2 pr-3">
                    <CustomSelect
                      compact
                      ariaLabel={`Role for ${u.full_name}`}
                      value={u.role}
                      onChange={(val) => changeRole(u, val)}
                      options={[
                        { value: "sales", label: "Sales" },
                        { value: "reviewer", label: "Reviewer" },
                        { value: "analyst", label: "Analyst" },
                        { value: "operator", label: "Operator" },
                        { value: "admin", label: "Admin" },
                        { value: "owner", label: "Owner" },
                      ]}
                    />
                  </td>
                  <td className="py-2 pr-3">{u.is_active ? "Active" : "Disabled"}</td>
                  <td className="py-2 text-right">
                    <button type="button" onClick={() => toggleMember(u)} className="text-brand-700 hover:underline font-medium">
                      {u.is_active ? "Disable" : "Enable"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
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
            <tr><th className="px-4 py-2.5">Email</th><th className="px-4 py-2.5">Reason</th><th className="px-4 py-2.5">Source</th><th className="px-4 py-2.5">Recorded</th><th className="px-4 py-2.5 text-right">Action</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {suppressions.map((s) => (
              <tr key={s.id}>
                <td className="px-4 py-2.5 font-mono text-xs text-slate-800">{s.email}</td>
                <td className="px-4 py-2.5"><StatusBadge value={s.reason} /></td>
                <td className="px-4 py-2.5 text-slate-600 text-xs">{s.source}</td>
                <td className="px-4 py-2.5 text-slate-500 text-xs">{new Date(s.created_at).toLocaleString()}</td>
                <td className="px-4 py-2.5 text-right">
                  <button type="button" onClick={() => removeSuppress(s.id)} className="text-xs font-medium text-rose-700 hover:underline">
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card p-4">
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
