"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { LayoutGrid, List } from "lucide-react";
import { apiFetch, formatINR, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { PipelineBar } from "@/components/crm/pipeline-bar";
import { Banner, ErrorState, type BannerMessage } from "@/components/ui/feedback";

const STAGES = [
  { id: "discovery", label: "Discovery" },
  { id: "qualified", label: "Qualified" },
  { id: "proposal_sent", label: "Proposal Sent" },
  { id: "negotiation", label: "Negotiation" },
  { id: "won", label: "Won" },
  { id: "lost", label: "Lost" },
] as const;

export default function CrmPage() {
  const [opps, setOpps] = useState<any[]>([]);
  const [tasks, setTasks] = useState<any[]>([]);
  const [meetings, setMeetings] = useState<any[]>([]);
  const [inbound, setInbound] = useState<any[]>([]);
  const [overview, setOverview] = useState<any>(null);
  const [newTask, setNewTask] = useState("");
  const [viewMode, setViewMode] = useState<"kanban" | "table">("kanban");
  const [dragOppId, setDragOppId] = useState<string | null>(null);
  const [dragOverStage, setDragOverStage] = useState<string | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [msg, setMsg] = useState<BannerMessage | null>(null);

  const load = async () => {
    setLoadErr("");
    try {
      const [o, t, m, inb, ov] = await Promise.all([
        apiFetch<any[]>("/opportunities"),
        apiFetch<any[]>("/tasks"),
        apiFetch<any[]>("/meetings"),
        apiFetch<any[]>("/leads?direction=inbound"),
        apiFetch<any>("/analytics/overview"),
      ]);
      setOpps(o);
      setTasks(t);
      setMeetings(m);
      setInbound(inb);
      setOverview(ov);
    } catch (err: any) {
      setLoadErr(err.message || "Failed to load CRM data.");
    }
  };

  useEffect(() => { load(); }, []);

  const addTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTask.trim()) return;
    setMsg(null);
    try {
      await apiFetch("/tasks", { method: "POST", body: JSON.stringify({ title: newTask }) });
      setNewTask("");
      await load();
    } catch (err: any) {
      setMsg({ tone: "error", text: err.message || "Failed to create task." });
    }
  };

  const toggleTask = async (t: any) => {
    setMsg(null);
    try {
      await apiFetch(`/tasks/${t.id}`, { method: "PATCH", body: JSON.stringify({ status: t.status === "done" ? "open" : "done" }) });
      await load();
    } catch (err: any) {
      setMsg({ tone: "error", text: err.message || "Failed to update task." });
    }
  };

  const updateStage = async (id: string, stage: string) => {
    const prevOpps = opps;
    setMsg(null);
    setOpps((prev) => prev.map((o) => (o.id === id ? { ...o, stage } : o)));
    try {
      await apiFetch(`/opportunities/${id}`, { method: "PATCH", body: JSON.stringify({ stage }) });
      await load();
    } catch (err: any) {
      setOpps(prevOpps);
      setMsg({ tone: "error", text: err.message || "Failed to update deal stage; reverted change." });
    }
  };

  const handleDrop = async (stageId: string) => {
    setDragOverStage(null);
    if (!dragOppId) return;
    const target = opps.find((o) => o.id === dragOppId);
    setDragOppId(null);
    if (!target || target.stage === stageId) return;
    await updateStage(target.id, stageId);
  };

  if (loadErr) {
    return (
      <div>
        <PageHeader title="CRM & Pipeline" description="Unified inbound and outbound pipeline." />
        <ErrorState message={loadErr} onRetry={load} />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="CRM & Pipeline"
        description="Unified inbound website inquiries and outbound opportunities, tasks, and meetings."
        actions={
          <div className="inline-flex rounded-xl bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("kanban")}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 min-h-[36px] rounded-lg font-medium ${
                viewMode === "kanban" ? "bg-white text-emerald-700 shadow-sm" : "text-slate-600"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" /> Kanban
            </button>
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 min-h-[36px] rounded-lg font-medium ${
                viewMode === "table" ? "bg-white text-emerald-700 shadow-sm" : "text-slate-600"
              }`}
            >
              <List className="h-3.5 w-3.5" aria-hidden="true" /> Table
            </button>
          </div>
        }
      />

      <Banner message={msg} onDismiss={() => setMsg(null)} className="mb-4" />

      {overview?.status_breakdown && (
        <div className="card p-5 mb-5">
          <PipelineBar byStatus={overview.status_breakdown} />
        </div>
      )}

      {viewMode === "kanban" ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3 mb-5">
          {STAGES.map((st) => {
            const colOpps = opps.filter((o) => o.stage === st.id);
            const colTotal = colOpps.reduce((sum, o) => sum + Number(o.estimated_value_inr || 0), 0);
            const isOver = dragOverStage === st.id;
            return (
              <div
                key={st.id}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOverStage(st.id);
                }}
                onDragLeave={() => setDragOverStage((cur) => (cur === st.id ? null : cur))}
                onDrop={() => handleDrop(st.id)}
                className={`card p-3 min-h-[240px] flex flex-col gap-2.5 transition-colors ${
                  isOver ? "border-emerald-500 ring-2 ring-emerald-500/30 bg-emerald-500/5" : ""
                }`}
              >
                <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                  <div>
                    <div className="text-xs font-semibold text-slate-900">{st.label}</div>
                    <div className="text-[10px] text-slate-500 tabular-nums">{formatINR(colTotal)}</div>
                  </div>
                  <span className="text-[10px] font-bold rounded-full bg-slate-100 px-2 py-0.5 text-slate-600 tabular-nums">
                    {colOpps.length}
                  </span>
                </div>
                <div className="space-y-2 flex-1">
                  {colOpps.map((o) => (
                    <div
                      key={o.id}
                      draggable
                      onDragStart={() => setDragOppId(o.id)}
                      onDragEnd={() => {
                        setDragOppId(null);
                        setDragOverStage(null);
                      }}
                      className="rounded-xl border border-slate-200 bg-white p-2.5 text-xs cursor-grab active:cursor-grabbing hover:border-emerald-400/60 shadow-sm space-y-1"
                    >
                      <div className="font-semibold text-slate-900 leading-snug">{o.title}</div>
                      <div className="text-[11px] text-slate-500 truncate">{o.business_name}</div>
                      <div className="text-[11px] font-semibold text-emerald-700 tabular-nums pt-0.5">
                        {formatINR(o.estimated_value_inr)}
                      </div>
                      <div className="pt-1.5" onClick={(e) => e.stopPropagation()}>
                        <CustomSelect
                          compact
                          value={o.stage}
                          onChange={(val) => updateStage(o.id, val)}
                          ariaLabel={`Move ${o.title} to stage`}
                          options={STAGES.map((s) => ({ value: s.id, label: s.label }))}
                        />
                      </div>
                    </div>
                  ))}
                  {colOpps.length === 0 && (
                    <div className="text-[11px] text-slate-400 text-center py-8 border border-dashed border-slate-200 rounded-xl">
                      Drop deal here
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="card overflow-x-auto mb-5">
          <div className="px-4 py-3 border-b border-slate-200 text-sm font-semibold text-slate-900">Active Opportunities</div>
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
              <tr>
                <th className="px-4 py-2.5">Opportunity</th>
                <th className="px-4 py-2.5">Business</th>
                <th className="px-4 py-2.5">Offering</th>
                <th className="px-4 py-2.5 text-right">Est. Value</th>
                <th className="px-4 py-2.5">Stage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {opps.map((o) => (
                <tr key={o.id}>
                  <td className="px-4 py-2.5 font-medium text-slate-900">{o.title}</td>
                  <td className="px-4 py-2.5 text-slate-600">{o.business_name} · {o.city}</td>
                  <td className="px-4 py-2.5 text-slate-600">{o.service_offering}</td>
                  <td className="px-4 py-2.5 text-right font-medium tabular-nums">{formatINR(o.estimated_value_inr)}</td>
                  <td className="px-4 py-2.5">
                    <CustomSelect
                      compact
                      value={o.stage}
                      onChange={(val) => updateStage(o.id, val)}
                      className="min-w-[140px]"
                      options={STAGES.map((s) => ({ value: s.id, label: s.label }))}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {inbound.length > 0 && (
        <div className="card overflow-x-auto mb-5">
          <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
            <span className="text-sm font-semibold text-slate-900">Inbound Website Inquiries ({inbound.length})</span>
            <Link href="/leads" className="text-xs font-medium text-brand-700 hover:underline">Open All Leads →</Link>
          </div>
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
              <tr>
                <th className="px-4 py-2.5">Organization / Contact</th>
                <th className="px-4 py-2.5">Project</th>
                <th className="px-4 py-2.5">Budget</th>
                <th className="px-4 py-2.5">Priority</th>
                <th className="px-4 py-2.5">Source / UTM</th>
                <th className="px-4 py-2.5">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {inbound.map((l) => (
                <tr key={l.id} className="hover:bg-slate-50">
                  <td className="px-4 py-2.5">
                    <Link href={`/leads/${l.id}`} className="font-medium text-slate-900 hover:text-brand-700">{l.business_name}</Link>
                    <div className="text-[11px] text-slate-500">{l.email}</div>
                  </td>
                  <td className="px-4 py-2.5 text-slate-700">{l.project_type || formatLabel(l.specialty)}</td>
                  <td className="px-4 py-2.5 text-slate-700">{l.budget || "—"}</td>
                  <td className="px-4 py-2.5"><StatusBadge value={l.priority || "medium"} /></td>
                  <td className="px-4 py-2.5 text-xs text-slate-500">{l.source}{l.utm_source ? ` · ${l.utm_source}` : ""}</td>
                  <td className="px-4 py-2.5"><StatusBadge value={l.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="card p-4">
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Sales Tasks</h2>
          <form onSubmit={addTask} className="flex gap-2 mb-3">
            <label htmlFor="crm-new-task" className="sr-only">New follow-up task</label>
            <input id="crm-new-task" className="input" placeholder="Add follow-up task..." value={newTask} onChange={(e) => setNewTask(e.target.value)} />
            <button type="submit" className="btn-primary shrink-0 min-h-[40px]">Add</button>
          </form>
          <div className="divide-y divide-slate-100">
            {tasks.map((t) => (
              <label key={t.id} className="flex items-center gap-2.5 py-2 cursor-pointer text-sm">
                <input type="checkbox" checked={t.status === "done"} onChange={() => toggleTask(t)} className="rounded border-slate-300 text-brand-700" />
                <span className={t.status === "done" ? "line-through text-slate-400" : "text-slate-800"}>{t.title}</span>
              </label>
            ))}
          </div>
        </div>

        <div className="card p-4">
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Scheduled Meetings</h2>
          <div className="divide-y divide-slate-100">
            {meetings.map((m) => (
              <div key={m.id} className="py-2.5 flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-medium text-slate-900">{m.title}</div>
                  <div className="text-xs text-slate-500">{m.business_name} · {new Date(m.scheduled_at).toLocaleString()} ({m.timezone})</div>
                </div>
                <StatusBadge value={m.status} />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
