"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Pencil, Play, Plus } from "lucide-react";
import { apiFetch, formatINR, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

const EMPTY_FORM = {
  name: "",
  description: "",
  target_cities: "Lucknow",
  specialties: "dermatology, dental",
  service_offering: "Doctor & Clinic Website Development",
  daily_limit: 15,
  budget_inr: 0,
};

export default function CampaignsPage() {
  const queryClient = useQueryClient();
  const { data: campaigns = [], isLoading: loading } = useQuery({
    queryKey: ["campaigns"],
    queryFn: () => apiFetch<any[]>("/campaigns"),
  });
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState(EMPTY_FORM);

  const load = async () => {
    await queryClient.invalidateQueries({ queryKey: ["campaigns"] });
  };

  const openNew = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setShowForm(true);
    setNotice("");
  };

  const openEdit = (c: any) => {
    setEditingId(c.id);
    setForm({
      name: c.name || "",
      description: c.description || "",
      target_cities: (c.target_cities || []).join(", "),
      specialties: (c.specialties || []).join(", "),
      service_offering: c.service_offering || "",
      daily_limit: Number(c.daily_limit || 15),
      budget_inr: Number(c.budget_inr || 0),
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
    const payload = {
      ...form,
      target_cities: form.target_cities.split(",").map((s) => s.trim()).filter(Boolean),
      specialties: form.specialties.split(",").map((s) => s.trim().toLowerCase().replace(/\s+/g, "_")).filter(Boolean),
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
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/${action}${action === "start" ? "?auto_run=true" : ""}`, { method: "POST" });
      if (action === "start" && res?.batch_dispatched) {
        setNotice("Campaign started and eligible lead pipeline batch queued (respecting daily limit).");
      }
      await load();
    } catch (err: any) {
      setNotice(err.message);
    }
  };

  const runBatch = async (id: string) => {
    setNotice("");
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/run-batch?max_leads=5`, { method: "POST" });
      setNotice(`Batch ${res.status}: processed ${res.processed} lead(s), skipped ${res.skipped} (remaining daily quota: ${res.remaining_quota ?? "—"}).`);
      await load();
    } catch (err: any) {
      setNotice(err.message);
    }
  };

  const assignLeads = async (id: string) => {
    setNotice("");
    try {
      const res = await apiFetch<any>(`/campaigns/${id}/assign-leads`, { method: "POST" });
      setNotice(`Assigned ${res.assigned} matching prospect(s) (${res.skipped} skipped/already assigned).`);
      await load();
    } catch (err: any) {
      setNotice(err.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="Campaigns"
        description="Manage healthcare acquisition campaigns. New campaigns are always saved as drafts first."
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
            <input className="input" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Lucknow Medical Stores Q1" />
          </div>
          <div>
            <label className="label">AKA Service offering</label>
            <input className="input" value={form.service_offering} onChange={(e) => setForm({ ...form, service_offering: e.target.value })} />
          </div>
          <div className="md:col-span-2">
            <label className="label">Description / targeting notes</label>
            <textarea className="input min-h-[70px]" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Optional notes about the campaign offer and qualification rules" />
          </div>
          <div>
            <label className="label">Target cities (comma-separated)</label>
            <input className="input" value={form.target_cities} onChange={(e) => setForm({ ...form, target_cities: e.target.value })} />
          </div>
          <div>
            <label className="label">Specialties (comma-separated)</label>
            <input className="input" value={form.specialties} onChange={(e) => setForm({ ...form, specialties: e.target.value })} placeholder="e.g. pharmacy, dermatology, dental" />
          </div>
          <div>
            <label className="label">Daily outreach limit</label>
            <input className="input" type="number" min={1} max={200} value={form.daily_limit} onChange={(e) => setForm({ ...form, daily_limit: Number(e.target.value) })} />
          </div>
          <div>
            <label className="label">Budget cap in INR (0 = no cap)</label>
            <input className="input" type="number" min={0} value={form.budget_inr} onChange={(e) => setForm({ ...form, budget_inr: Number(e.target.value) })} />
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
          {campaigns.map((c) => (
            <div key={c.id} className="card p-5 flex flex-col justify-between gap-4">
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">{c.name}</h2>
                    <p className="text-xs text-slate-500 mt-0.5">{c.service_offering}</p>
                  </div>
                  <StatusBadge value={c.status} />
                </div>
                <p className="text-sm text-slate-600 mt-2">{c.description || "No description provided."}</p>
                <div className="grid grid-cols-3 gap-3 mt-4 pt-3 border-t border-slate-100 text-xs">
                  <div><div className="text-slate-500">Cities</div><div className="font-medium text-slate-900 mt-0.5">{(c.target_cities || []).join(", ")}</div></div>
                  <div><div className="text-slate-500">Leads</div><div className="font-medium text-slate-900 mt-0.5 tabular-nums">{c.lead_count}</div></div>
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
                  <button onClick={() => openEdit(c)} className="btn-secondary text-xs py-1.5 px-3">
                    <Pencil className="h-3.5 w-3.5" /> Edit
                  </button>
                  <button onClick={() => assignLeads(c.id)} className="btn-secondary text-xs py-1.5 px-3">
                    Assign Leads
                  </button>
                  {c.status === "draft" && (
                    <button onClick={() => transition(c.id, "start")} className="btn-primary text-xs py-1.5 px-3">
                      <Play className="h-3.5 w-3.5" /> Start
                    </button>
                  )}
                  {c.status === "active" && (
                    <>
                      <button onClick={() => runBatch(c.id)} className="btn-primary text-xs py-1.5 px-3">
                        Run Batch
                      </button>
                      <button onClick={() => transition(c.id, "pause")} className="btn-secondary text-xs py-1.5 px-3">
                        <Pause className="h-3.5 w-3.5" /> Pause
                      </button>
                    </>
                  )}
                  {c.status === "paused" && (
                    <button onClick={() => transition(c.id, "resume")} className="btn-primary text-xs py-1.5 px-3">
                      <Play className="h-3.5 w-3.5" /> Resume
                    </button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
