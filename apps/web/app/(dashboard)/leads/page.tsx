"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, GitMerge, Plus, Upload } from "lucide-react";
import { API_BASE, CATEGORY_SUGGESTIONS, apiFetch, apiFetchWithMeta, formatLabel, getToken } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { TimeRangeFilter } from "@/components/ui/time-range-filter";
import { InfiniteScrollSentinel } from "@/components/ui/infinite-scroll-sentinel";

const LEADS_PAGE_SIZE = 25;

function LeadsContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const searchParams = useSearchParams();
  const [search, setSearch] = useState("");
  const [city, setCity] = useState("");
  const [status, setStatus] = useState("");
  const [direction, setDirection] = useState("");
  const [days, setDays] = useState("");
  const [campaignId, setCampaignId] = useState(searchParams.get("campaign_id") || "");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [assignTarget, setAssignTarget] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [showDupes, setShowDupes] = useState(false);
  const [dupeGroups, setDupeGroups] = useState<any[]>([]);
  const [loadingDupes, setLoadingDupes] = useState(false);
  const [msg, setMsg] = useState("");

  const openDuplicates = async () => {
    const next = !showDupes;
    setShowDupes(next);
    if (!next) return;
    setLoadingDupes(true);
    try {
      const rows = await apiFetch<any[]>("/leads/duplicates", { cache: "no-store" });
      setDupeGroups(rows);
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setLoadingDupes(false);
    }
  };

  const mergePair = async (keepId: string, mergeId: string) => {
    setMsg("");
    try {
      const res = await apiFetch<any>("/leads/merge", {
        method: "POST",
        body: JSON.stringify({ keep_id: keepId, merge_id: mergeId }),
      });
      setMsg(`Merged duplicate "${res.merged_name}" cleanly.`);
      const rows = await apiFetch<any[]>("/leads/duplicates", { cache: "no-store" });
      setDupeGroups(rows);
      await refreshAll();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const [form, setForm] = useState({
    business_name: "",
    specialty: "school",
    city: "Lucknow",
    website_url: "",
    email: "",
    phone: "",
    campaign_id: "",
  });

  useEffect(() => {
    const param = searchParams.get("campaign_id");
    if (param !== null) setCampaignId(param);
  }, [searchParams]);

  const queryStr = (() => {
    const q = new URLSearchParams();
    if (search) q.set("search", search);
    if (city) q.set("city", city);
    if (status) q.set("status", status);
    if (direction) q.set("direction", direction);
    if (campaignId) q.set("campaign_id", campaignId);
    if (days) q.set("days", days);
    return q.toString();
  })();

  useEffect(() => {
    setSelectedIds([]);
  }, [queryStr]);

  const {
    data: leadsPages,
    isLoading: leadsLoading,
    isFetchingNextPage,
    hasNextPage,
    fetchNextPage,
  } = useInfiniteQuery({
    queryKey: ["leads", queryStr],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const qs = new URLSearchParams(queryStr);
      qs.set("limit", String(LEADS_PAGE_SIZE));
      qs.set("offset", String(pageParam));
      return apiFetchWithMeta<any[]>(`/leads?${qs.toString()}`);
    },
    getNextPageParam: (lastPage, allPages) => {
      if (!lastPage.meta?.has_more) return undefined;
      return allPages.reduce((sum, p) => sum + (p.data?.length || 0), 0);
    },
  });

  const leads = useMemo(() => {
    const seen = new Set<string>();
    const merged: any[] = [];
    for (const page of leadsPages?.pages || []) {
      for (const item of page.data || []) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          merged.push(item);
        }
      }
    }
    return merged;
  }, [leadsPages]);

  const totalLeads = leadsPages?.pages?.[0]?.meta?.total;

  const { data: campaigns = [] } = useQuery({
    queryKey: ["campaigns"],
    queryFn: () => apiFetch<any[]>("/campaigns"),
  });

  const refreshAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["leads"] }),
      queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
    ]);
  };

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectAll = () => {
    if (selectedIds.length === leads.length) setSelectedIds([]);
    else setSelectedIds(leads.map((l) => l.id));
  };

  const handleBulkAssign = async () => {
    if (!assignTarget || selectedIds.length === 0) return;
    setMsg("");
    try {
      const res = await apiFetch<any>(`/campaigns/${assignTarget}/leads`, {
        method: "POST",
        body: JSON.stringify({ lead_ids: selectedIds }),
      });
      setMsg(`Assigned ${res.assigned} prospect(s) to campaign (${res.skipped} already assigned/skipped).`);
      setSelectedIds([]);
      await refreshAll();
    } catch (err: any) {
      setMsg(err.message);
    }
  };

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg("");
    try {
      await apiFetch("/leads", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          specialty: form.specialty.trim().toLowerCase().replace(/\s+/g, "_") || "general",
          campaign_id: form.campaign_id || null,
        }),
      });
      setShowAdd(false);
      setForm({ business_name: "", specialty: "school", city: "Lucknow", website_url: "", email: "", phone: "", campaign_id: "" });
      setMsg("Prospect created with source provenance and initial score.");
      await refreshAll();
    } catch (err: any) {
      setMsg(err.message);
    }
  };

  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const qs = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
      const res = await apiFetch<any>(`/leads/import${qs}`, { method: "POST", body: fd });
      const assignedNote = campaignId ? `, ${res.assigned_to_campaign ?? 0} assigned to campaign` : "";
      setMsg(`Imported ${res.created} leads (${res.duplicates} duplicates skipped${assignedNote}).`);
      await refreshAll();
    } catch (err: any) {
      setMsg(err.message);
    } finally {
      e.target.value = "";
    }
  };

  const handleExport = async () => {
    setMsg("");
    try {
      const token = getToken();
      const resp = await fetch(`${API_BASE}/leads/export?${queryStr}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "include",
      });
      if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "aka-leads-export.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      setMsg(err.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="Prospects"
        description="Unified business database across any industry with campaign assignments, audit scores, and lifecycle tracking."
        actions={
          <>
            <button type="button" onClick={openDuplicates} className="btn-secondary">
              <GitMerge className="h-4 w-4" />
              Duplicates
            </button>
            <button type="button" onClick={handleExport} className="btn-secondary">
              <Download className="h-4 w-4" />
              Export CSV
            </button>
            <label className="btn-secondary cursor-pointer focus-within:ring-2 focus-within:ring-primary/40">
              <Upload className="h-4 w-4" aria-hidden="true" />
              Import CSV
              <input type="file" accept=".csv" className="sr-only" onChange={handleImport} />
            </label>
            <button onClick={() => setShowAdd(!showAdd)} className="btn-primary">
              <Plus className="h-4 w-4" />
              Add Prospect
            </button>
          </>
        }
      />

      {msg && (
        <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{msg}</div>
      )}

      {showDupes && (
        <div className="card p-4 mb-4 space-y-3 border-amber-500/30">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Duplicate Review & Merge</h2>
            <button type="button" onClick={() => setShowDupes(false)} className="text-xs text-slate-500 hover:text-slate-900">Close</button>
          </div>
          {loadingDupes ? (
            <p className="text-xs text-slate-500">Scanning prospects for duplicates…</p>
          ) : dupeGroups.length === 0 ? (
            <p className="text-xs text-emerald-600 font-medium">No duplicate prospects detected.</p>
          ) : (
            <div className="space-y-3">
              {dupeGroups.map((g, idx) => (
                <div key={idx} className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2">
                  <div className="text-[11px] font-semibold uppercase text-amber-600">{g.reason}</div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                    {g.leads.map((cand: any) => {
                      const other = g.leads.find((x: any) => x.id !== cand.id);
                      return (
                        <div key={cand.id} className="rounded-lg bg-white border border-slate-200 p-3 text-xs flex flex-col justify-between gap-2">
                          <div>
                            <div className="font-semibold text-slate-900">{cand.business_name}</div>
                            <div className="text-slate-500 mt-0.5">{cand.city} · {cand.source} · {cand.website_domain || "No domain"}</div>
                            <div className="text-slate-500">{cand.email || "No email"} · {cand.phone || "No phone"}</div>
                          </div>
                          {other && (
                            <button
                              type="button"
                              onClick={() => mergePair(cand.id, other.id)}
                              className="btn-primary text-[11px] py-1 px-2.5 self-start"
                            >
                              Keep This & Merge Other
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {showAdd && (
        <form onSubmit={handleAdd} className="card p-4 mb-4 grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label htmlFor="lead-name" className="label">Business / organization name *</label>
            <input id="lead-name" className="input" required value={form.business_name} onChange={(e) => setForm({ ...form, business_name: e.target.value })} />
          </div>
          <div>
            <label htmlFor="lead-specialty" className="label">Category / specialty</label>
            <input id="lead-specialty" list="lead-category-suggestions" className="input" value={form.specialty} onChange={(e) => setForm({ ...form, specialty: e.target.value })} placeholder="e.g. school, pharmacy, restaurant" />
            <datalist id="lead-category-suggestions">
              {CATEGORY_SUGGESTIONS.map((cat) => (
                <option key={cat} value={cat}>{formatLabel(cat)}</option>
              ))}
            </datalist>
          </div>
          <div>
            <label htmlFor="lead-city" className="label">City</label>
            <input id="lead-city" className="input" value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} />
          </div>
          <div>
            <label htmlFor="lead-website" className="label">Website URL</label>
            <input id="lead-website" className="input" placeholder="https://example.com" value={form.website_url} onChange={(e) => setForm({ ...form, website_url: e.target.value })} />
          </div>
          <div>
            <label htmlFor="lead-email" className="label">Email</label>
            <input id="lead-email" className="input" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </div>
          <div>
            <label htmlFor="lead-phone" className="label">Phone</label>
            <input id="lead-phone" className="input" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          </div>
          <div className="md:col-span-2">
            <label htmlFor="lead-campaign" className="label">Assign to campaign (optional)</label>
            <CustomSelect
              id="lead-campaign"
              value={form.campaign_id}
              onChange={(val) => setForm({ ...form, campaign_id: val })}
              options={[
                { value: "", label: "No campaign" },
                ...campaigns.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
          </div>
          <div className="flex items-end justify-end gap-2">
            <button type="button" onClick={() => setShowAdd(false)} className="btn-secondary">Cancel</button>
            <button type="submit" className="btn-primary">Save Prospect</button>
          </div>
        </form>
      )}

      <div className="card p-3 mb-4 flex flex-wrap items-center gap-2">
        <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
          {[
            { value: "", label: "All" },
            { value: "inbound", label: "Inbound" },
            { value: "outbound", label: "Outbound" },
          ].map((tab) => (
            <button
              key={tab.label}
              type="button"
              onClick={() => setDirection(tab.value)}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                direction === tab.value ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <input className="input max-w-xs" placeholder="Search business, email, domain..." value={search} onChange={(e) => setSearch(e.target.value)} />
        <input className="input max-w-[140px]" placeholder="Filter city" value={city} onChange={(e) => setCity(e.target.value)} />
        <CustomSelect
          className="min-w-[180px] max-w-[220px]"
          value={campaignId}
          onChange={setCampaignId}
          placeholder="All campaigns"
          options={[
            { value: "", label: "All campaigns" },
            ...campaigns.map((c) => ({ value: c.id, label: c.name })),
          ]}
        />
        <CustomSelect
          className="min-w-[160px] max-w-[190px]"
          value={status}
          onChange={setStatus}
          placeholder="All statuses"
          options={[
            { value: "", label: "All statuses" },
            { value: "discovered", label: "Discovered" },
            { value: "researching", label: "Researching" },
            { value: "qualified", label: "Qualified" },
            { value: "ready_for_review", label: "Ready for Review" },
            { value: "approved", label: "Approved" },
            { value: "contacted", label: "Contacted" },
            { value: "engaged", label: "Engaged" },
            { value: "opportunity", label: "Opportunity" },
            { value: "suppressed", label: "Suppressed" },
          ]}
        />
        <TimeRangeFilter value={days} onChange={setDays} ariaLabel="Filter prospects by time range" />
      </div>

      {selectedIds.length > 0 && (
        <div className="mb-3 card px-3 py-2 flex flex-wrap items-center justify-between gap-2 bg-brand-50/40 border-teal-200">
          <span className="text-xs font-medium text-brand-800">{selectedIds.length} prospect(s) selected</span>
          <div className="flex items-center gap-2">
            <CustomSelect
              compact
              className="min-w-[190px] max-w-[240px]"
              value={assignTarget}
              onChange={setAssignTarget}
              placeholder="Select campaign..."
              options={[
                { value: "", label: "Select campaign..." },
                ...campaigns.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
            <button type="button" onClick={handleBulkAssign} disabled={!assignTarget} className="btn-primary text-xs py-1.5 px-3">
              Assign to Campaign
            </button>
          </div>
        </div>
      )}

      <div className="card overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs font-medium text-slate-600 uppercase">
            <tr>
              <th className="px-3 py-2.5 w-8">
                <input type="checkbox" checked={leads.length > 0 && selectedIds.length === leads.length} onChange={toggleSelectAll} />
              </th>
              <th className="px-4 py-2.5">Business</th>
              <th className="px-4 py-2.5">Channel</th>
              <th className="px-4 py-2.5">Category</th>
              <th className="px-4 py-2.5">City</th>
              <th className="px-4 py-2.5 text-right">Audit</th>
              <th className="px-4 py-2.5 text-right">Score</th>
              <th className="px-4 py-2.5">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {leads.map((l) => (
              <tr
                key={l.id}
                onClick={() => router.push(`/leads/${l.id}`)}
                className="hover:bg-slate-50 cursor-pointer transition-colors"
              >
                <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}>
                  <input type="checkbox" checked={selectedIds.includes(l.id)} onChange={() => toggleSelect(l.id)} />
                </td>
                <td className="px-4 py-2.5">
                  <Link
                    href={`/leads/${l.id}`}
                    onClick={(e) => e.stopPropagation()}
                    className="font-medium text-slate-900 hover:text-brand-700"
                  >
                    {l.business_name}
                  </Link>
                  <div className="flex flex-wrap items-center gap-1 mt-0.5">
                    <span className="text-[11px] text-slate-500">{l.source}{l.utm_source ? ` · utm:${l.utm_source}` : ""}</span>
                    {(l.campaigns || []).map((c: any) => (
                      <span key={c.id} className="text-[10px] rounded bg-brand-50 border border-teal-200 px-1.5 py-0.5 text-brand-700">
                        {c.name}
                      </span>
                    ))}
                  </div>
                </td>
                <td className="px-4 py-2.5">
                  <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium border ${
                    l.direction === "inbound"
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-slate-50 text-slate-600 border-slate-200"
                  }`}>
                    {formatLabel(l.direction || "outbound")}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-slate-600">{formatLabel(l.specialty)}</td>
                <td className="px-4 py-2.5 text-slate-600">{l.city || "—"}</td>
                <td className="px-4 py-2.5 text-right tabular-nums text-slate-700">{l.audit_score != null ? `${l.audit_score}` : "—"}</td>
                <td className="px-4 py-2.5 text-right tabular-nums font-medium text-slate-900">{l.opportunity_score != null ? `${l.opportunity_score}` : "—"}</td>
                <td className="px-4 py-2.5"><StatusBadge value={l.status} /></td>
              </tr>
            ))}
            {leadsLoading && leads.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-6 text-center text-slate-500">Loading prospects…</td></tr>
            )}
            {!leadsLoading && leads.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-6 text-center text-slate-500">No prospects match the current filters.</td></tr>
            )}
          </tbody>
        </table>
        <InfiniteScrollSentinel
          loaded={leads.length}
          total={totalLeads}
          hasMore={Boolean(hasNextPage)}
          isLoading={leadsLoading}
          isFetchingMore={isFetchingNextPage}
          onLoadMore={() => fetchNextPage()}
          itemLabel="prospects"
          className="border-t border-slate-100"
        />
      </div>
    </div>
  );
}

export default function LeadsPage() {
  return (
    <Suspense fallback={<div className="text-sm text-slate-500 p-4">Loading prospects…</div>}>
      <LeadsContent />
    </Suspense>
  );
}
