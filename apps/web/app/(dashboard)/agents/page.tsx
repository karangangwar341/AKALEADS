"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { apiFetch, formatINR, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { LangGraphLiveCanvas } from "@/components/agents/langgraph-live-canvas";

export default function AgentsPage() {
  const [runs, setRuns] = useState<any[]>([]);
  const [prompts, setPrompts] = useState<any[]>([]);
  const [graph, setGraph] = useState<any | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [livePolling, setLivePolling] = useState(true);
  const [lastUpdated, setLastUpdated] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({
    agent_name: "personalization",
    version: "v1.1",
    system_prompt: "",
    model_preference: "local",
    description: "",
  });

  const load = useCallback((bypassCache = false) => {
    const opts = bypassCache ? { cache: "no-store" as RequestCache } : {};
    return Promise.all([
      apiFetch<any[]>("/agents/runs", opts),
      apiFetch<any[]>("/agents/prompts", opts),
      apiFetch<any>("/agents/graph", opts),
    ])
      .then(([r, p, g]) => {
        setRuns(r);
        setPrompts(p);
        setGraph(g);
        setLastUpdated(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    load(false);
  }, [load]);

  useEffect(() => {
    if (!livePolling) return;
    const id = window.setInterval(() => {
      if (!document.hidden) load(true);
    }, 5000);
    const onVis = () => {
      if (!document.hidden) load(true);
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [livePolling, load]);

  const createDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice("");
    try {
      await apiFetch("/agents/prompts", { method: "POST", body: JSON.stringify(form) });
      setShowNew(false);
      setForm({ agent_name: "personalization", version: "v1.2", system_prompt: "", model_preference: "local", description: "" });
      setNotice("Draft prompt saved. Review before publishing.");
      await load(true);
    } catch (err: any) {
      setNotice(err.message);
    }
  };

  const publishPrompt = async (id: string) => {
    setNotice("");
    try {
      const res = await apiFetch<any>(`/agents/prompts/${id}/publish`, { method: "POST" });
      setNotice(`Published ${res.agent_name} ${res.version}. Previous version archived.`);
      await load(true);
    } catch (err: any) {
      setNotice(err.message);
    }
  };

  return (
    <div>
      <PageHeader
        title="AI Studio"
        description="Live LangGraph agent topology, real tool integrations, node execution traces, and controlled prompt versions."
        actions={
          <button onClick={() => setShowNew(!showNew)} className="btn-primary">
            <Plus className="h-4 w-4" /> New Draft Prompt
          </button>
        }
      />

      {notice && <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{notice}</div>}

      {graph && (
        <LangGraphLiveCanvas
          graph={graph}
          runs={runs}
          selectedRunId={selectedRunId}
          onSelectRun={setSelectedRunId}
          livePolling={livePolling}
          onTogglePolling={() => setLivePolling((v) => !v)}
          onRefresh={() => load(true)}
          lastUpdated={lastUpdated}
        />
      )}

      {showNew && (
        <form onSubmit={createDraft} className="card p-4 mb-5 grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="label">Agent name</label>
            <input className="input" required value={form.agent_name} onChange={(e) => setForm({ ...form, agent_name: e.target.value })} />
          </div>
          <div>
            <label className="label">Version</label>
            <input className="input" required value={form.version} onChange={(e) => setForm({ ...form, version: e.target.value })} />
          </div>
          <div>
            <label className="label">Model preference</label>
            <CustomSelect
              value={form.model_preference}
              onChange={(val) => setForm({ ...form, model_preference: val })}
              options={[
                { value: "local", label: "Local (Deterministic)" },
                { value: "openai", label: "OpenAI" },
                { value: "gemini", label: "Google Gemini" },
                { value: "groq", label: "Groq" },
                { value: "openrouter", label: "OpenRouter" },
              ]}
            />
          </div>
          <div className="md:col-span-3">
            <label className="label">System prompt (saved as draft — never edits live directly)</label>
            <textarea className="input min-h-[80px]" required value={form.system_prompt} onChange={(e) => setForm({ ...form, system_prompt: e.target.value })} />
          </div>
          <div className="md:col-span-3 flex justify-end gap-2">
            <button type="button" onClick={() => setShowNew(false)} className="btn-secondary">Cancel</button>
            <button type="submit" className="btn-primary">Save Draft</button>
          </div>
        </form>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-5">
        {runs.map((r) => {
          const isSelected = selectedRunId === r.id;
          return (
            <button
              key={r.id}
              type="button"
              onClick={() => setSelectedRunId(r.id)}
              className={`card p-4 text-left transition-all hover:border-emerald-400/60 ${
                isSelected ? "ring-2 ring-emerald-500/40 border-emerald-500/50" : ""
              }`}
            >
              <div className="flex items-start justify-between gap-2 mb-3">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    {r.lead_name ? `${r.lead_name} — ` : ""}
                    {formatLabel(r.workflow_name)}
                  </h2>
                  <p className="text-xs text-slate-500">Model: {r.model_used} · Tokens: {r.total_tokens} · Cost: {formatINR(r.estimated_cost_inr)}</p>
                </div>
                <StatusBadge value={r.status} />
              </div>
              <div className="space-y-1.5 border-t border-slate-100 pt-2.5">
                {(r.steps || []).map((s: any) => (
                  <div key={s.id} className="flex items-center justify-between text-xs">
                    <span className="font-mono text-slate-700">{s.node_name}</span>
                    <span className="text-slate-500 tabular-nums">{s.execution_time_ms} ms</span>
                  </div>
                ))}
              </div>
            </button>
          );
        })}
      </div>

      <div className="card overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 text-sm font-semibold text-slate-900">Controlled Prompt Versions</div>
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
            <tr>
              <th className="px-4 py-2.5">Agent</th>
              <th className="px-4 py-2.5">Version</th>
              <th className="px-4 py-2.5">System Prompt</th>
              <th className="px-4 py-2.5">Model</th>
              <th className="px-4 py-2.5">Status</th>
              <th className="px-4 py-2.5 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {prompts.map((p) => (
              <tr key={p.id}>
                <td className="px-4 py-2.5 font-medium text-slate-900">{formatLabel(p.agent_name)}</td>
                <td className="px-4 py-2.5 font-mono text-xs">{p.version}</td>
                <td className="px-4 py-2.5 text-xs text-slate-600 max-w-md">{p.system_prompt}</td>
                <td className="px-4 py-2.5 text-xs text-slate-600">{p.model_preference}</td>
                <td className="px-4 py-2.5"><StatusBadge value={p.status === "published" ? "active" : p.status} /></td>
                <td className="px-4 py-2.5 text-right">
                  {p.status === "draft" && (
                    <button onClick={() => publishPrompt(p.id)} className="text-xs font-medium text-brand-700 hover:underline">
                      Publish
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
