"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, CheckCircle2, ExternalLink, Globe, MessageCircle, Plus, Sparkles, Trash2 } from "lucide-react";
import { apiFetch, formatLabel, safeHref } from "@/lib/api";
import { buildDefaultWhatsAppIntro, buildWhatsAppUrl } from "@/lib/whatsapp";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { CustomDatePicker } from "@/components/ui/custom-date-picker";
import { Banner, ErrorState } from "@/components/ui/feedback";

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
  const [loadErr, setLoadErr] = useState("");
  const [auditMode, setAuditMode] = useState<"auto" | "browser">("auto");
  const [newNoteBody, setNewNoteBody] = useState("");
  const [tagInput, setTagInput] = useState("");
  const [showAddContact, setShowAddContact] = useState(false);
  const [contactForm, setContactForm] = useState({
    full_name: "",
    role_title: "",
    email: "",
    phone: "",
    is_primary: false,
    verified: false,
  });

  const load = async () => {
    setLoadErr("");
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
    load().catch((e) => setLoadErr(e.message || "Failed to load prospect profile."));
  }, [id]);

  const addContact = async (e: React.FormEvent) => {
    e.preventDefault();
    setNote("");
    try {
      await apiFetch(`/leads/${id}/contacts`, {
        method: "POST",
        body: JSON.stringify(contactForm),
      });
      setContactForm({ full_name: "", role_title: "", email: "", phone: "", is_primary: false, verified: false });
      setShowAddContact(false);
      setNote("Contact saved.");
      await load();
    } catch (e: any) {
      setNote(e.message);
    }
  };

  const toggleContactVerified = async (c: any) => {
    try {
      await apiFetch(`/leads/${id}/contacts/${c.id}`, {
        method: "PATCH",
        body: JSON.stringify({ verified: !c.verified }),
      });
      await load();
    } catch (e: any) {
      setNote(e.message);
    }
  };

  const deleteContact = async (contactId: string) => {
    try {
      await apiFetch(`/leads/${id}/contacts/${contactId}`, { method: "DELETE" });
      setNote("Contact removed.");
      await load();
    } catch (e: any) {
      setNote(e.message);
    }
  };

  const runResearch = async () => {
    setBusy(true);
    setNote("");
    try {
      const res = await apiFetch<any>(`/leads/${id}/research`, { method: "POST" });
      setNote(
        `Detailed research dossier refreshed${res?.contacts_added ? ` · ${res.contacts_added} public contact(s) added` : ""}.`
      );
      await load();
      setTab("Research");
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
      await apiFetch(`/leads/${id}/audits`, {
        method: "POST",
        body: JSON.stringify({ force_browser: auditMode === "browser" }),
      });
      setNote(
        auditMode === "browser"
          ? "Full browser (Crawl4AI) website audit completed and evidence saved."
          : "Website audit completed and structured evidence saved."
      );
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

  if (loadErr) {
    return (
      <div>
        <Link href="/leads" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800 mb-2">
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> Back to Prospects
        </Link>
        <ErrorState message={loadErr} onRetry={() => load().catch((e) => setLoadErr(e.message))} />
      </div>
    );
  }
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
            {(() => {
              const waUrl = buildWhatsAppUrl(
                lead.phone,
                buildDefaultWhatsAppIntro({
                  businessName: lead.business_name,
                  city: lead.city,
                  auditScore: lead.audit_score,
                })
              );
              return waUrl ? (
                <a href={waUrl} target="_blank" rel="noopener noreferrer" className="btn-secondary text-emerald-600 border-emerald-500/30">
                  <MessageCircle className="h-4 w-4" /> WhatsApp Draft
                </a>
              ) : null;
            })()}
            <button onClick={runResearch} disabled={busy} className="btn-secondary">
              <Sparkles className="h-4 w-4" /> Run Research
            </button>
            <div className="inline-flex items-center gap-1.5">
              <CustomSelect
                compact
                className="w-[128px]"
                value={auditMode}
                onChange={(val) => setAuditMode(val as "auto" | "browser")}
                options={[
                  { value: "auto", label: "Fast Auto" },
                  { value: "browser", label: "Crawl4AI" },
                ]}
              />
              <button onClick={runAudit} disabled={busy || !lead.website_url} className="btn-secondary">
                <Globe className="h-4 w-4" /> Audit Website
              </button>
            </div>
            <button onClick={runPipeline} disabled={busy} className="btn-primary">
              Run Full Pipeline
            </button>
          </>
        }
      />

      <Banner message={note} onDismiss={() => setNote("")} className="mb-4" />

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
            <div className="flex justify-between items-center gap-2"><span className="text-slate-500">Priority</span>
              <CustomSelect
                compact
                className="w-[130px]"
                value={lead.priority || "medium"}
                onChange={(val) => updateField({ priority: val })}
                options={[
                  { value: "low", label: "Low" },
                  { value: "medium", label: "Medium" },
                  { value: "high", label: "High" },
                ]}
              />
            </div>
            <div className="flex justify-between items-center gap-2"><span className="text-slate-500">Owner</span>
              <CustomSelect
                compact
                className="w-[165px]"
                value={lead.assignee_id || ""}
                onChange={(val) => updateField({ assignee_id: val || null })}
                options={[
                  { value: "", label: "Unassigned" },
                  ...users.map((u) => ({ value: u.id, label: u.full_name })),
                ]}
              />
            </div>
            <div className="pt-1">
              <label className="label">Next Follow-Up</label>
              <CustomDatePicker
                compact
                value={lead.next_follow_up_at ? lead.next_follow_up_at.slice(0, 10) : ""}
                onChange={(iso) => updateField({ next_follow_up_at: iso ? `${iso}T10:00:00Z` : "" })}
                placeholder="Schedule follow-up"
              />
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
                <CustomSelect
                  compact
                  className="flex-1 min-w-0"
                  value={assignCampaignId}
                  onChange={setAssignCampaignId}
                  placeholder="Add to campaign..."
                  options={[
                    { value: "", label: "Add to campaign..." },
                    ...campaigns
                      .filter((c) => !(lead.campaigns || []).some((lc: any) => lc.id === c.id))
                      .map((c) => ({ value: c.id, label: c.name })),
                  ]}
                />
                <button type="button" onClick={assignToCampaign} disabled={!assignCampaignId} className="btn-secondary text-xs py-1.5 px-2.5 shrink-0">Add</button>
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
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-slate-500">
              Store decision-makers and outreach contacts (owners, founders, principals, doctors, managers, pharmacists, or public enquiry desks).
            </p>
            <button type="button" onClick={() => setShowAddContact((v) => !v)} className="btn-primary text-xs py-1.5 px-3">
              <Plus className="h-3.5 w-3.5" /> Add Contact
            </button>
          </div>

          {showAddContact && (
            <form onSubmit={addContact} className="card p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className="label">Full name *</label>
                <input className="input" required value={contactForm.full_name} onChange={(e) => setContactForm({ ...contactForm, full_name: e.target.value })} placeholder="e.g. Dr. Asma Parveen / Rajesh Sharma" />
              </div>
              <div>
                <label className="label">Role / Title</label>
                <input className="input" value={contactForm.role_title} onChange={(e) => setContactForm({ ...contactForm, role_title: e.target.value })} placeholder="e.g. Owner, Principal, Manager, Reception" />
              </div>
              <div>
                <label className="label">Email</label>
                <input className="input" type="email" value={contactForm.email} onChange={(e) => setContactForm({ ...contactForm, email: e.target.value })} placeholder="contact@domain.com" />
              </div>
              <div>
                <label className="label">Phone</label>
                <input className="input" value={contactForm.phone} onChange={(e) => setContactForm({ ...contactForm, phone: e.target.value })} placeholder="+91-..." />
              </div>
              <div className="flex items-center gap-4 text-xs text-slate-600">
                <label className="inline-flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" checked={contactForm.is_primary} onChange={(e) => setContactForm({ ...contactForm, is_primary: e.target.checked })} />
                  Primary contact
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" checked={contactForm.verified} onChange={(e) => setContactForm({ ...contactForm, verified: e.target.checked })} />
                  Verified
                </label>
              </div>
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setShowAddContact(false)} className="btn-secondary text-xs">Cancel</button>
                <button type="submit" className="btn-primary text-xs">Save Contact</button>
              </div>
            </form>
          )}

          <div className="card overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
                <tr>
                  <th className="px-4 py-2.5">Name</th>
                  <th className="px-4 py-2.5">Role</th>
                  <th className="px-4 py-2.5">Email</th>
                  <th className="px-4 py-2.5">Phone</th>
                  <th className="px-4 py-2.5">Source</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(lead.contacts || []).map((c: any) => (
                  <tr key={c.id}>
                    <td className="px-4 py-2.5 font-medium">
                      {c.full_name}
                      {c.is_primary && (
                        <span className="ml-1.5 text-[10px] rounded bg-brand-50 border border-teal-200 px-1.5 py-0.5 text-brand-700">Primary</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{c.role_title || "—"}</td>
                    <td className="px-4 py-2.5">{c.email || "—"}</td>
                    <td className="px-4 py-2.5">{c.phone || "—"}</td>
                    <td className="px-4 py-2.5 text-xs text-slate-500">{formatLabel(c.source || "manual")}</td>
                    <td className="px-4 py-2.5">
                      <button
                        type="button"
                        onClick={() => toggleContactVerified(c)}
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium border ${
                          c.verified
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-slate-50 text-slate-600 border-slate-200 hover:border-emerald-300"
                        }`}
                      >
                        <CheckCircle2 className="h-3 w-3" />
                        {c.verified ? "Verified" : "Unverified"}
                      </button>
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <button type="button" onClick={() => deleteContact(c.id)} className="text-slate-400 hover:text-rose-600 p-1" title="Remove contact">
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
                {(!lead.contacts || lead.contacts.length === 0) && (
                  <tr>
                    <td colSpan={7} className="px-4 py-6 text-center text-slate-500">
                      No contacts linked yet. Add a decision-maker above, or run Research / Audit Website to surface publicly listed contact emails automatically.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "Research" && (() => {
        const latestRun = (lead.research_runs || [])[0];
        const dp = latestRun?.digital_presence || {};
        const report = dp?.report || null;
        const psi = dp?.pagespeed || {};
        const webSignals = dp?.web_signals || [];

        return (
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs text-slate-500">
                Deep intelligence combines audit findings, Google Lighthouse metrics, and public web mentions — strictly grounded in observed evidence.
              </p>
              <button type="button" onClick={runResearch} disabled={busy} className="btn-secondary text-xs py-1.5 px-3 shrink-0">
                <Sparkles className="h-3.5 w-3.5" /> {busy ? "Researching…" : "Run Detailed Research"}
              </button>
            </div>

            {report && (
              <>
                <div className="card p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-slate-900">Executive Summary</h2>
                    <span className="text-[11px] text-slate-500">
                      Model: <span className="font-mono">{latestRun.model_used}</span> · Confidence {Math.round((latestRun.confidence || 0) * 100)}%
                    </span>
                  </div>
                  <p className="text-sm text-slate-700 leading-relaxed">{report.executive_summary}</p>
                  <p className="text-xs text-slate-600">{report.business_overview}</p>
                  <div className="pt-2 border-t border-slate-100 text-xs">
                    <span className="text-slate-500">Recommended Offering: </span>
                    <span className="font-semibold text-brand-700">{report.recommended_service}</span>
                  </div>
                </div>

                <div className="card p-4 space-y-3">
                  <h2 className="text-sm font-semibold text-slate-900">Digital Presence Snapshot</h2>
                  <p className="text-xs text-slate-600">{report.digital_presence_assessment}</p>
                  <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-6 gap-2.5 text-xs">
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                      <div className="text-slate-500">Audit Score</div>
                      <div className="font-semibold text-slate-900 mt-0.5 tabular-nums">{dp.audit_score ?? "—"}</div>
                    </div>
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                      <div className="text-slate-500">LH Perf</div>
                      <div className="font-semibold text-slate-900 mt-0.5 tabular-nums">{psi.performance_score ?? "—"}</div>
                    </div>
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                      <div className="text-slate-500">Mobile LCP</div>
                      <div className="font-semibold text-slate-900 mt-0.5 tabular-nums">{psi.lcp_ms != null ? `${(psi.lcp_ms / 1000).toFixed(2)}s` : "—"}</div>
                    </div>
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                      <div className="text-slate-500">HTML / Scripts</div>
                      <div className="font-semibold text-slate-900 mt-0.5 tabular-nums">{dp.html_kb ? `${dp.html_kb} KB` : "—"} / {dp.script_count ?? "—"}</div>
                    </div>
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                      <div className="text-slate-500">WhatsApp CTA</div>
                      <div className="font-semibold text-slate-900 mt-0.5">{dp.has_whatsapp_cta == null ? "—" : dp.has_whatsapp_cta ? "Yes" : "No"}</div>
                    </div>
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                      <div className="text-slate-500">Schema.org</div>
                      <div className="font-semibold text-slate-900 mt-0.5">{dp.has_schema_org == null ? "—" : dp.has_schema_org ? "Yes" : "No"}</div>
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <div className="card p-4">
                    <h3 className="text-sm font-semibold text-slate-900 mb-2">Observed Pain Points</h3>
                    <ul className="space-y-1.5 text-sm text-slate-700 list-disc pl-4">
                      {(report.pain_points || []).map((p: string, idx: number) => <li key={idx}>{p}</li>)}
                    </ul>
                  </div>
                  <div className="card p-4">
                    <h3 className="text-sm font-semibold text-slate-900 mb-2">Recommended AKA Solutions</h3>
                    <ul className="space-y-1.5 text-sm text-slate-700 list-disc pl-4">
                      {(report.recommended_solutions || []).map((s: string, idx: number) => <li key={idx}>{s}</li>)}
                    </ul>
                  </div>
                  <div className="card p-4">
                    <h3 className="text-sm font-semibold text-slate-900 mb-2">Outreach Pitch Angles</h3>
                    <ul className="space-y-1.5 text-sm text-slate-700 list-disc pl-4">
                      {(report.pitch_angles || []).map((p: string, idx: number) => <li key={idx}>{p}</li>)}
                    </ul>
                  </div>
                  <div className="card p-4">
                    <h3 className="text-sm font-semibold text-slate-900 mb-2">Discovery Call Questions</h3>
                    <ul className="space-y-1.5 text-sm text-slate-700 list-disc pl-4">
                      {(report.discovery_questions || []).map((q: string, idx: number) => <li key={idx}>{q}</li>)}
                    </ul>
                    {(report.decision_maker_hints || []).length > 0 && (
                      <div className="mt-3 pt-2 border-t border-slate-100">
                        <div className="text-[11px] font-semibold uppercase text-slate-500 mb-1">Public Decision-Maker Hints (Unverified)</div>
                        <ul className="text-xs text-slate-600 list-disc pl-4 space-y-0.5">
                          {report.decision_maker_hints.map((h: string, idx: number) => <li key={idx}>{h}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                </div>

                {webSignals.length > 0 && (
                  <div className="card p-4">
                    <h3 className="text-sm font-semibold text-slate-900 mb-2">Public Web Sources ({webSignals.length})</h3>
                    <div className="space-y-2">
                      {webSignals.map((s: any, idx: number) => {
                        const href = safeHref(s.url);
                        return (
                          <div key={idx} className="rounded bg-slate-50 border border-slate-200 p-2.5 text-xs">
                            {href ? (
                              <a href={href} target="_blank" rel="noopener noreferrer" className="font-medium text-brand-700 hover:underline inline-flex items-center gap-1">
                                {s.title || s.url} <ExternalLink className="h-3 w-3" aria-hidden="true" />
                              </a>
                            ) : (
                              <span className="font-medium text-slate-700">{s.title || s.url}</span>
                            )}
                            {s.snippet && <p className="text-slate-600 mt-1">{s.snippet}</p>}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </>
            )}

            <div className="space-y-2.5">
              <h3 className="text-xs font-semibold uppercase text-slate-500">
                Research Evidence Feed ({(lead.research_findings || []).length})
              </h3>
              {(lead.research_findings || []).map((f: any) => (
                <div key={f.id} className="card p-3.5">
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[11px] font-medium uppercase text-slate-500">{formatLabel(f.category)} · {f.fact_type}</span>
                    <span className="text-[11px] text-slate-500">Confidence {Math.round((f.confidence || 0) * 100)}%</span>
                  </div>
                  <p className="text-sm text-slate-800">{f.finding}</p>
                </div>
              ))}
              {(!lead.research_findings || lead.research_findings.length === 0) && (
                <div className="card p-6 text-center text-sm text-slate-500">No research findings yet. Click &ldquo;Run Detailed Research&rdquo; above.</div>
              )}
            </div>
          </div>
        );
      })()}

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
