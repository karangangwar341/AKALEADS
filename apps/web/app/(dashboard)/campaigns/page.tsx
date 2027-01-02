"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Compass, Pause, Pencil, Play, Plus } from "lucide-react";
import { CATEGORY_SUGGESTIONS, INDUSTRY_SUGGESTIONS, apiFetch, formatINR, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";

const EMPTY_FORM = {
  name: "",
  description: "",
  target_industry: "general",
  target_cities: "Lucknow",
  specialties: "school",
  service_offering: "Website & Custom Software Development",
  daily_limit: 15,
  budget_inr: 0,
  website_filter: "any",
  messaging_prompt: "",
  reference_links: "",
};

export default function CampaignsPage() {
  const queryClient = useQueryClient();
  const { data: campaigns = [], isLoading: loading } = useQuery({
    queryKey: ["campaigns"],
    queryFn: () => apiFetch<any[]>("/campaigns"),
  });
  const { data: wsSettings } = useQuery({
    queryKey: ["workspace-settings"],
    queryFn: () => apiFetch<any>("/settings/workspace"),
  });
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState(EMPTY_FORM);

  const load = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
      queryClient.invalidateQueries({ queryKey: ["leads"] }),
      queryClient.invalidateQueries({ queryKey: ["discovery-jobs"] }),
    ]);
  };

  const openNew = () => {
    setEditingId(null);
    setForm({
      ...EMPTY_FORM,
      daily_limit: Number(wsSettings?.default_daily_limit || 15),
    });
    setShowForm(true);
    setNotice("");
  };

  const openEdit = (c: any) => {
    setEditingId(c.id);
    setForm({
      name: c.name || "",
      description: c.description || "",
      target_industry: c.target_industry || "general",
      target_cities: (c.target_cities || []).join(", "),
      specialties: (c.specialties || []).join(", "),
      service_offering: c.service_offering || "",
      daily_limit: Number(c.daily_limit || wsSettings?.default_daily_limit || 15),
      budget_inr: Number(c.budget_inr || 0),
      website_filter: c.qualification_criteria?.website_filter || "any",
      messaging_prompt: c.qualification_criteria?.messaging_prompt || "",
      reference_links: Array.isArray(c.qualification_criteria?.reference_links)
        ? c.qualification_criteria.reference_links.join("\n")
        : "",
    });
    setShowForm(true);
    setNotice("");
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingId(null);
    setForm(EMPTY_FORM);
  };

  const saveCampaign = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setNotice("");
    const { website_filter, messaging_prompt, reference_links, ...restForm } = form;
    const cleanLinks = reference_links
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter((s) => /^https?:\/\//i.test(s));
    const payload = {
      ...restForm,
      target_industry: form.target_industry.trim().toLowerCase().replace(/\s+/g, "_") || "general",
      target_cities: form.target_cities.split(",").map((s) => s.trim()).filter(Boolean),
      specialties: form.specialties.split(",").map((s) => s.trim().toLowerCase().replace(/\s+/g, "_")).filter(Boolean),
      qualification_criteria: {
        website_filter,
        messaging_prompt: messaging_prompt.trim(),
        reference_links: cleanLinks,
      },
    };
    try {
      if (editingId) {
        await apiFetch(`/campaigns/${editingId}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        setNotice("Campaign updated.");
      } else {
        await apiFetch("/campaigns", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setNotice("Campaign saved as draft.");
      }
      closeForm();
      await load();
    } catch (err: any) {
      setNotice(err.message);
    } finally {
      setSaving(false);
    }
  };

  const transition = async (id: string, action: "start" | "pause" | "resume") => {
    setNotice("");
    setBusyId(id);
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/${action}${action === "start" ? "?auto_run=true" : ""}`, { method: "POST" });
      if (action === "start" && res?.batch_dispatched) {
        setNotice("Campaign started and eligible lead pipeline batch queued (respecting daily limit).");
      }
      await load();
    } catch (err: any) {
      setNotice(err.message);
    } finally {
      setBusyId(null);
    }
  };

  const runBatch = async (id: string) => {
    setNotice("");
    setBusyId(id);
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/run-batch?max_leads=5`, { method: "POST" });
      setNotice(`Batch ${res.status}: processed ${res.processed} lead(s), skipped ${res.skipped} (remaining daily quota: ${res.remaining_quota ?? "—"}).`);
      await load();
    } catch (err: any) {
      setNotice(err.message);
    } finally {
      setBusyId(null);
    }
  };

  const discoverAndRun = async (id: string) => {
    setNotice("");
    setBusyId(id);
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/discover-and-run?max_discovery=6&max_leads=5`, { method: "POST" });
      const d = res.discovery || {};
      const b = res.batch || {};
      setNotice(
        `Discovered ${d.raw_count ?? 0} match(es) (${d.discovered_added ?? 0} new, ${d.assigned_to_campaign ?? 0} assigned) · ` +
        `Pipeline processed ${b.processed ?? 0} lead(s) (remaining daily quota: ${b.remaining_quota ?? "—"}).`
      );
      await load();
    } catch (err: any) {
      setNotice(err.message);
    } finally {
      setBusyId(null);
    }
  };

  const assignLeads = async (id: string) => {
    setNotice("");
    setBusyId(id);
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/assign-leads`, { method: "POST" });
      setNotice(`Assigned ${res.assigned} matching prospect(s) (${res.skipped} skipped/already assigned).`);
      await load();
    } catch (err: any) {
      setNotice(err.message);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <PageHeader
        title="Campaigns"
        description="Manage acquisition campaigns across any industry (schools, healthcare, pharmacies, hospitality, retail, B2B). New campaigns save as drafts first."
        actions={
          <button onClick={openNew} className="btn-primary">
            <Plus className="h-4 w-4" /> New Campaign
          </button>
        }
      />

      {notice && (
        <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{notice}</div>
      )}

      {showForm && (
        <form onSubmit={saveCampaign} className="card p-4 mb-5 grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="md:col-span-2 text-sm font-semibold text-slate-900">
            {editingId ? "Edit Campaign" : "New Campaign (saved as draft)"}
          </div>
          <div>
            <label className="label">Campaign name *</label>
            <input className="input" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Lucknow Private Schools ERP & Website" />
          </div>
          <div>
            <label className="label">AKA Service offering</label>
            <input className="input" value={form.service_offering} onChange={(e) => setForm({ ...form, service_offering: e.target.value })} placeholder="e.g. School Website & Fee Management Portal" />
          </div>
          <div className="md:col-span-2">
            <label className="label">Description / targeting notes</label>
            <textarea className="input min-h-[70px]" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Optional notes about the campaign offer and qualification rules" />
          </div>
          <div>
            <label className="label">Target industry</label>
            <input className="input" list="industry-suggestions" value={form.target_industry} onChange={(e) => setForm({ ...form, target_industry: e.target.value })} placeholder="e.g. education, healthcare, hospitality" />
            <datalist id="industry-suggestions">
              {INDUSTRY_SUGGESTIONS.map((ind) => (
                <option key={ind} value={ind}>{formatLabel(ind)}</option>
              ))}
            </datalist>
          </div>
          <div>
            <label className="label">Target cities (comma-separated)</label>
            <input className="input" value={form.target_cities} onChange={(e) => setForm({ ...form, target_cities: e.target.value })} />
          </div>
          <div>
            <label className="label">Categories / specialties (comma-separated)</label>
            <input className="input" list="campaign-category-suggestions" value={form.specialties} onChange={(e) => setForm({ ...form, specialties: e.target.value })} placeholder="e.g. school, coaching, pharmacy, restaurant" />
            <datalist id="campaign-category-suggestions">
              {CATEGORY_SUGGESTIONS.map((cat) => (
                <option key={cat} value={cat}>{formatLabel(cat)}</option>
              ))}
            </datalist>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="label">Daily limit</label>
              <input className="input tabular-nums" type="number" min={1} max={500} value={form.daily_limit} onChange={(e) => setForm({ ...form, daily_limit: Number(e.target.value) })} />
            </div>
            <div>
              <label className="label">Budget cap INR (0 = no cap)</label>
              <input className="input tabular-nums" type="number" min={0} value={form.budget_inr} onChange={(e) => setForm({ ...form, budget_inr: Number(e.target.value) })} />
            </div>
            <div>
              <label className="label">Website targeting</label>
              <CustomSelect
                value={form.website_filter}
                onChange={(val) => setForm({ ...form, website_filter: val })}
                options={[
                  { value: "any", label: "Any business" },
                  { value: "prefer_no_website", label: "Prefer no website first" },
                  { value: "no_website_only", label: "No website only" },
                ]}
              />
            </div>
          </div>
          <div className="md:col-span-2 grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-slate-100">
            <div>
              <label className="label">Message Style / Custom AI Prompt (Email &amp; WhatsApp)</label>
              <textarea
                className="input min-h-[82px] text-xs"
                value={form.messaging_prompt}
                onChange={(e) => setForm({ ...form, messaging_prompt: e.target.value })}
                placeholder="e.g. Mention that per applicable government guidelines, we can help them set up a compliant public portal with verified details. Keep the tone helpful, never threatening."
              />
            </div>
            <div>
              <label className="label">Official Reference / Guideline Links (one https:// URL per line)</label>
              <textarea
                className="input min-h-[82px] text-xs font-mono"
                value={form.reference_links}
                onChange={(e) => setForm({ ...form, reference_links: e.target.value })}
                placeholder={"https://official-gov-portal.gov.in/guideline-page\nhttps://..."}
              />
              <p className="text-[11px] text-slate-500 mt-1">Only links you provide here are cited — the AI will never invent circular numbers or URLs.</p>
            </div>
          </div>
          <div className="md:col-span-2 flex justify-end gap-2">
            <button type="button" onClick={closeForm} className="btn-secondary">Cancel</button>
            <button type="submit" disabled={saving} className="btn-primary">
              {saving ? "Saving…" : editingId ? "Save Changes" : "Save as Draft"}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {[...Array(2)].map((_, i) => (
            <div key={i} className="card p-5 h-52 animate-pulse bg-slate-100/70" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {campaigns.map((c) => {
            const isBusy = busyId === c.id;
            return (
              <div key={c.id} className="card p-5 flex flex-col justify-between gap-4">
                <div>
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h2 className="text-base font-semibold text-slate-900">{c.name}</h2>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {c.service_offering} · <span className="text-slate-600">{formatLabel(c.target_industry)}</span>
                      </p>
                    </div>
                    <StatusBadge value={c.status} />
                  </div>
                  <p className="text-sm text-slate-600 mt-2">{c.description || "No description provided."}</p>
                  <div className="grid grid-cols-3 gap-3 mt-4 pt-3 border-t border-slate-100 text-xs">
                    <div><div className="text-slate-500">Cities</div><div className="font-medium text-slate-900 mt-0.5">{(c.target_cities || []).join(", ")}</div></div>
                    <div>
                      <div className="text-slate-500">Leads</div>
                      <Link href={`/leads?campaign_id=${c.id}`} className="font-medium text-brand-700 hover:underline mt-0.5 inline-block tabular-nums">
                        {c.lead_count} →
                      </Link>
                    </div>
                    <div>
                      <div className="text-slate-500">Budget</div>
                      <div className="font-medium text-slate-900 mt-0.5 tabular-nums">
                        {c.budget_inr > 0 ? `${formatINR(c.spent_inr)} / ${formatINR(c.budget_inr)}` : "No cap"}
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 mt-3">
                    {(c.specialties || []).map((s: string) => (
                      <span key={s} className="text-[11px] bg-slate-100 text-slate-600 px-2 py-0.5 rounded">{formatLabel(s)}</span>
                    ))}
                  </div>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100">
                  <span className="text-[11px] text-slate-500">Daily limit: {c.daily_limit} · Approval required</span>
                  <div className="flex flex-wrap gap-2">
                    <button onClick={() => openEdit(c)} disabled={isBusy} className="btn-secondary text-xs py-1.5 px-3">
                      <Pencil className="h-3.5 w-3.5" /> Edit
                    </button>
                    <button onClick={() => assignLeads(c.id)} disabled={isBusy} className="btn-secondary text-xs py-1.5 px-3">
                      Assign Leads
                    </button>
                    {c.status === "draft" && (
                      <button onClick={() => transition(c.id, "start")} disabled={isBusy} className="btn-primary text-xs py-1.5 px-3">
                        <Play className="h-3.5 w-3.5" /> Start
                      </button>
                    )}
                    {c.status === "active" && (
                      <>
                        <button onClick={() => discoverAndRun(c.id)} disabled={isBusy} className="btn-secondary text-xs py-1.5 px-3">
                          <Compass className="h-3.5 w-3.5" /> {isBusy ? "Working…" : "Discover & Run"}
                        </button>
                        <button onClick={() => runBatch(c.id)} disabled={isBusy} className="btn-primary text-xs py-1.5 px-3">
                          Run Batch
                        </button>
                        <button onClick={() => transition(c.id, "pause")} disabled={isBusy} className="btn-secondary text-xs py-1.5 px-3">
                          <Pause className="h-3.5 w-3.5" /> Pause
                        </button>
                      </>
                    )}
                    {c.status === "paused" && (
                      <button onClick={() => transition(c.id, "resume")} disabled={isBusy} className="btn-primary text-xs py-1.5 px-3">
                        <Play className="h-3.5 w-3.5" /> Resume
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
