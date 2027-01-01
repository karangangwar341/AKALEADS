"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetch, formatINR, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { PipelineBar } from "@/components/crm/pipeline-bar";

export default function CrmPage() {
  const [opps, setOpps] = useState<any[]>([]);
  const [tasks, setTasks] = useState<any[]>([]);
  const [meetings, setMeetings] = useState<any[]>([]);
  const [inbound, setInbound] = useState<any[]>([]);
  const [overview, setOverview] = useState<any>(null);
  const [newTask, setNewTask] = useState("");

  const load = async () => {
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
  };

  useEffect(() => { load().catch(() => {}); }, []);

  const addTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTask.trim()) return;
    await apiFetch("/tasks", { method: "POST", body: JSON.stringify({ title: newTask }) });
    setNewTask("");
    await load();
  };

  const toggleTask = async (t: any) => {
    await apiFetch(`/tasks/${t.id}`, { method: "PATCH", body: JSON.stringify({ status: t.status === "done" ? "open" : "done" }) });
    await load();
  };

  const updateStage = async (id: string, stage: string) => {
    await apiFetch(`/opportunities/${id}`, { method: "PATCH", body: JSON.stringify({ stage }) });
    await load();
  };

  return (
    <div>
      <PageHeader
        title="CRM & Pipeline"
        description="Unified inbound website inquiries and outbound opportunities, tasks, and meetings."
      />

      {overview?.status_breakdown && (
        <div className="card p-5 mb-5">
          <PipelineBar byStatus={overview.status_breakdown} />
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
                    options={[
                      { value: "discovery", label: "Discovery" },
                      { value: "qualified", label: "Qualified" },
                      { value: "proposal_sent", label: "Proposal Sent" },
                      { value: "negotiation", label: "Negotiation" },
                      { value: "won", label: "Won" },
                      { value: "lost", label: "Lost" },
                    ]}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="card p-4">
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Sales Tasks</h2>
          <form onSubmit={addTask} className="flex gap-2 mb-3">
            <input className="input" placeholder="Add follow-up task..." value={newTask} onChange={(e) => setNewTask(e.target.value)} />
            <button type="submit" className="btn-primary shrink-0">Add</button>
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
