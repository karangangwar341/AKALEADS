"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, Globe, Sparkles } from "lucide-react";
import { apiFetch, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

const TABS = ["Overview", "Notes", "Contacts", "Research", "Website Audit", "Activities", "Sources"] as const;

export default function LeadDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [lead, setLead] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [campaigns, setCampaigns] = useState<any[]>([]);
  const [assignCampaignId, setAssignCampaignId] = useState("");
  const [tab, setTab] = useState<(typeof TABS)[number]>("Overview");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [newNoteBody, setNewNoteBody] = useState("");
  const [tagInput, setTagInput] = useState("");

  const load = async () => {
    const [d, u, c] = await Promise.all([
      apiFetch(`/leads/${id}`),
      apiFetch<any[]>("/users/options").catch(() => []),
      apiFetch<any[]>("/campaigns").catch(() => []),
    ]);
    setLead(d);
    setUsers(u);
    setCampaigns(c);
    setTagInput((d.tags || []).join(", "));
  };

  const assignToCampaign = async () => {
    if (!assignCampaignId) return;
    setNote("");
    try {
      await apiFetch(`/campaigns/${assignCampaignId}/leads`, {
        method: "POST",
        body: JSON.stringify({ lead_ids: [id] }),
      });
      setAssignCampaignId("");
      setNote("Prospect assigned to campaign.");
      await load();
    } catch (e: any) {
      setNote(e.message);
    }
  };

  const removeFromCampaign = async (cid: string) => {
    setNote("");
    try {
      await apiFetch(`/campaigns/${cid}/leads/${id}`, { method: "DELETE" });
      setNote("Prospect removed from campaign.");
      await load();
    } catch (e: any) {
      setNote(e.message);
    }
  };

  const addNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newNoteBody.trim()) return;
    await apiFetch(`/leads/${id}/notes`, { method: "POST", body: JSON.stringify({ body: newNoteBody }) });
    setNewNoteBody("");
    await load();
  };

  const saveTags = async () => {
    const tags = tagInput.split(",").map((s) => s.trim()).filter(Boolean);
    await apiFetch(`/leads/${id}/tags`, { method: "PUT", body: JSON.stringify({ tags }) });
    setNote("Lead tags updated.");
    await load();
  };

  const updateField = async (patch: Record<string, any>) => {
    await apiFetch(`/leads/${id}`, { method: "PATCH", body: JSON.stringify(patch) });
    await load();
  };

  useEffect(() => {
    load().catch((e) => setNote(e.message));
  }, [id]);

  const runResearch = async () => {
    setBusy(true);
    setNote("");
    try {
      await apiFetch(`/leads/${id}/research`, { method: "POST" });
      setNote("Research profile and explainable opportunity score refreshed.");
      await load();
    } catch (e: any) {
      setNote(e.message);
    } finally {
      setBusy(false);
    }
  };

  const runAudit = async () => {
    setBusy(true);
    setNote("");
    try {
      await apiFetch(`/leads/${id}/audits`, { method: "POST", body: JSON.stringify({}) });
      setNote("Website audit completed and structured evidence saved.");
      await load();
      setTab("Website Audit");
    } catch (e: any) {
      setNote(e.message);
    } finally {
      setBusy(false);
    }
  };

  const runPipeline = async () => {
    setBusy(true);
    setNote("");
    try {
      const res = await apiFetch<any>(`/leads/${id}/run-pipeline`, {
        method: "POST",
        body: JSON.stringify({ skip_live_crawl: !lead?.website_url }),
      });
      setNote(`Pipeline finished (${res.status}) · Score ${res.opportunity_score}${res.approval_id ? " · Draft queued in Approval Center." : ""}`);
      await load();
    } catch (e: any) {
      setNote(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (!lead) return <div className="text-sm text-slate-500">Loading prospect profile...</div>;

  const breakdown = lead.score_breakdown || {};
  const factors = breakdown.factors || {};
  const explanations = breakdown.explanations || {};

  return (
    <div>
      <Link href="/leads" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800 mb-2">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to Prospects
      </Link>
      <PageHeader
        title={lead.business_name}
        description={`${formatLabel(lead.specialty)} · ${lead.city}, ${lead.state}`}
        actions={
          <>
            <button onClick={runResearch} disabled={busy} className="btn-secondary">
              <Sparkles className="h-4 w-4" /> Run Research
            </button>
            <button onClick={runAudit} disabled={busy || !lead.website_url} className="btn-secondary">
              <Globe className="h-4 w-4" /> Audit Website
            </button>
            <button onClick={runPipeline} disabled={busy} className="btn-primary">
              Run Full Pipeline
            </button>
          </>
        }
      />

      {note && <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{note}</div>}

      <div className="flex gap-1 border-b border-slate-200 mb-4 overflow-x-auto">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-3 py-2 text-sm font-medium whitespace-nowrap border-b-2 transition-colors ${
              tab === t ? "border-brand-700 text-brand-700" : "border-transparent text-slate-600 hover:text-slate-900"
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "Overview" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="card p-4 space-y-2.5 text-sm">
            <h2 className="font-semibold text-slate-900">CRM Profile & Controls</h2>
            <div className="flex justify-between"><span className="text-slate-500">Channel</span><span className="font-medium capitalize">{lead.direction || "outbound"}</span></div>
            <div className="flex justify-between"><span className="text-slate-500">Status</span><StatusBadge value={lead.status} /></div>
            <div className="flex justify-between items-center"><span className="text-slate-500">Priority</span>
              <select className="rounded border border-slate-300 bg-white px-2 py-1 text-xs" value={lead.priority || "medium"} onChange={(e) => updateField({ priority: e.target.value })}>
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
            </div>
            <div className="flex justify-between items-center gap-2"><span className="text-slate-500">Owner</span>
              <select className="rounded border border-slate-300 bg-white px-2 py-1 text-xs max-w-[160px]" value={lead.assignee_id || ""} onChange={(e) => updateField({ assignee_id: e.target.value || null })}>
                <option value="">Unassigned</option>
                {users.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
              </select>
            </div>
            <div className="pt-1">
              <label className="label">Next Follow-Up</label>
              <input type="date" className="input py-1.5 text-xs" value={lead.next_follow_up_at ? lead.next_follow_up_at.slice(0, 10) : ""} onChange={(e) => updateField({ next_follow_up_at: e.target.value ? `${e.target.value}T10:00:00Z` : "" })} />
            </div>
            <div className="pt-1">
              <label className="label">Tags (comma-separated)</label>
              <div className="flex gap-1.5">
                <input className="input py-1.5 text-xs" value={tagInput} onChange={(e) => setTagInput(e.target.value)} placeholder="school-erp, hot-lead" />
                <button type="button" onClick={saveTags} className="btn-secondary text-xs py-1.5 px-2.5">Save</button>
              </div>
            </div>
            <div className="border-t border-slate-100 pt-2 space-y-1.5">
              <label className="label">Campaigns</label>
              <div className="flex flex-wrap gap-1.5">
                {(lead.campaigns || []).map((c: any) => (
                  <span key={c.id} className="inline-flex items-center gap-1 rounded bg-brand-50 border border-teal-200 px-2 py-0.5 text-[11px] text-brand-700">
                    {c.name}
                    <button type="button" onClick={() => removeFromCampaign(c.id)} className="hover:text-red-600 font-semibold" title="Remove from campaign">×</button>
                  </span>
                ))}
                {(!lead.campaigns || lead.campaigns.length === 0) && (
                  <span className="text-xs text-slate-500">Not assigned to any campaign.</span>
                )}
              </div>
              <div className="flex gap-1.5">
                <select className="input py-1.5 text-xs" value={assignCampaignId} onChange={(e) => setAssignCampaignId(e.target.value)}>
                  <option value="">Add to campaign...</option>
                  {campaigns.filter((c) => !(lead.campaigns || []).some((lc: any) => lc.id === c.id)).map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
                <button type="button" onClick={assignToCampaign} disabled={!assignCampaignId} className="btn-secondary text-xs py-1.5 px-2.5">Add</button>
              </div>
            </div>
            <div className="border-t border-slate-100 pt-2 space-y-1.5">
              <div className="flex justify-between"><span className="text-slate-500">Email</span><span className="truncate max-w-[180px]">{lead.email || "—"}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Phone</span><span>{lead.phone || "—"}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Budget</span><span>{lead.budget || "—"}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Project</span><span>{lead.project_type || "—"}</span></div>
              {(lead.utm_source || lead.utm_campaign) && (
                <div className="flex justify-between"><span className="text-slate-500">UTM</span><span className="text-xs font-mono">{lead.utm_source || "—"} / {lead.utm_campaign || "—"}</span></div>
              )}
              <div className="flex justify-between"><span className="text-slate-500">Audit Score</span><span className="font-medium tabular-nums">{lead.audit_score ?? "—"}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Opp. Score</span><span className="font-semibold text-brand-700 tabular-nums">{lead.opportunity_score ?? "—"}</span></div>
            </div>
          </div>

          <div className="lg:col-span-2 space-y-4">
            {lead.inquiry_message && (
              <div className="card p-4">
                <h2 className="text-sm font-semibold text-slate-900 mb-2">Inbound Inquiry Message</h2>
                <p className="text-sm text-slate-700 whitespace-pre-line">{lead.inquiry_message}</p>
              </div>
            )}
            <div className="card p-4">
              <h2 className="text-sm font-semibold text-slate-900 mb-3">Explainable Opportunity Score Breakdown</h2>
              <div className="space-y-3">
                {Object.entries(factors).map(([k, v]: [string, any]) => (
                  <div key={k}>
                    <div className="flex justify-between text-xs mb-1">
                      <span className="font-medium text-slate-700">{formatLabel(k)}</span>
                      <span className="tabular-nums text-slate-900">{v}/100</span>
                    </div>
                    <div className="h-2 bg-slate-100 rounded overflow-hidden">
                      <div className="h-full bg-brand-700" style={{ width: `${Math.min(100, Number(v))}%` }} />
                    </div>
                    <p className="text-[11px] text-slate-500 mt-0.5">{explanations[k]}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {tab === "Notes" && (
        <div className="space-y-4">
          <form onSubmit={addNote} className="card p-4 space-y-2">
            <label className="label">Add Internal CRM Note</label>
            <textarea className="input min-h-[80px]" placeholder="Record call notes, demo feedback, or pricing discussions..." value={newNoteBody} onChange={(e) => setNewNoteBody(e.target.value)} />
            <button type="submit" className="btn-primary text-xs">Save Note</button>
          </form>
          <div className="space-y-2.5">
            {(lead.lead_notes || []).map((n: any) => (
              <div key={n.id} className="card p-4">
                <p className="text-sm text-slate-800 whitespace-pre-line">{n.body}</p>
                <div className="text-xs text-slate-500 mt-1.5">{n.author_name} · {new Date(n.created_at).toLocaleString()}</div>
              </div>
            ))}
            {(!lead.lead_notes || lead.lead_notes.length === 0) && (
              <div className="card p-6 text-center text-sm text-slate-500">No CRM notes recorded yet.</div>
            )}
          </div>
        </div>
      )}

      {tab === "Contacts" && (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
              <tr><th className="px-4 py-2.5">Name</th><th className="px-4 py-2.5">Role</th><th className="px-4 py-2.5">Email</th><th className="px-4 py-2.5">Phone</th><th className="px-4 py-2.5">Verified</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(lead.contacts || []).map((c: any) => (
                <tr key={c.id}><td className="px-4 py-2.5 font-medium">{c.full_name}</td><td className="px-4 py-2.5 text-slate-600">{c.role_title}</td><td className="px-4 py-2.5">{c.email || "—"}</td><td className="px-4 py-2.5">{c.phone || "—"}</td><td className="px-4 py-2.5">{c.verified ? "Verified" : "Unverified"}</td></tr>
              ))}
              {(!lead.contacts || lead.contacts.length === 0) && <tr><td colSpan={5} className="px-4 py-6 text-center text-slate-500">No contacts linked yet.</td></tr>}
            </tbody>
          </table>
        </div>
      )}

      {tab === "Research" && (
        <div className="space-y-3">
          {(lead.research_findings || []).map((f: any) => (
            <div key={f.id} className="card p-4">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs font-medium uppercase text-slate-500">{formatLabel(f.category)} · {f.fact_type}</span>
                <span className="text-xs text-slate-500">Confidence {Math.round((f.confidence || 0) * 100)}%</span>
              </div>
              <p className="text-sm text-slate-800">{f.finding}</p>
            </div>
          ))}
          {(!lead.research_findings || lead.research_findings.length === 0) && (
            <div className="card p-6 text-center text-sm text-slate-500">No research findings yet. Click &ldquo;Run Research&rdquo; above.</div>
          )}
        </div>
      )}

      {tab === "Website Audit" && (
        <div className="space-y-3">
          {(lead.audits || []).map((a: any) => (
            <div key={a.id} className="card p-4 flex items-center justify-between">
              <div>
                <div className="text-sm font-medium text-slate-900">{a.target_url}</div>
                <div className="text-xs text-slate-500">Score: {a.overall_score ?? "—"} · {a.recommended_service}</div>
              </div>
              <div className="flex items-center gap-3">
                <StatusBadge value={a.status} />
                <Link href={`/audits/${a.id}`} className="text-xs font-medium text-brand-700 hover:underline">View evidence →</Link>
              </div>
            </div>
          ))}
          {(!lead.audits || lead.audits.length === 0) && (
            <div className="card p-6 text-center text-sm text-slate-500">No audits yet. Click &ldquo;Audit Website&rdquo; to inspect.</div>
          )}
        </div>
      )}

      {tab === "Activities" && (
        <div className="card divide-y divide-slate-100">
          {(lead.activities || []).map((a: any) => (
            <div key={a.id} className="p-3.5 flex items-start justify-between gap-3">
              <div>
                <div className="text-sm text-slate-800">{a.summary}</div>
                <div className="text-xs text-slate-500">{formatLabel(a.activity_type)} · {a.actor_name}</div>
              </div>
              <span className="text-xs text-slate-400 whitespace-nowrap">{new Date(a.created_at).toLocaleString()}</span>
            </div>
          ))}
          {(!lead.activities || lead.activities.length === 0) && <div className="p-6 text-center text-sm text-slate-500">No activities recorded.</div>}
        </div>
      )}

      {tab === "Sources" && (
        <div className="card divide-y divide-slate-100">
          {(lead.sources || []).map((s: any) => (
            <div key={s.id} className="p-3.5 text-sm flex items-center justify-between">
              <div>
                <div className="font-medium text-slate-900">{formatLabel(s.provider)}</div>
                <div className="text-xs text-slate-500">External ID: {s.external_id || "—"}</div>
              </div>
              <span className="text-xs text-slate-400">{new Date(s.retrieved_at).toLocaleString()}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
