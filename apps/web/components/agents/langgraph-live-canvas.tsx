"use client";

import { useMemo, useState } from "react";
import {
  Bot,
  Cpu,
  Database,
  Pause,
  Play,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  Wrench,
  X,
} from "lucide-react";
import { formatLabel } from "@/lib/api";

type ViewMode = "prospect" | "discovery" | "system";

interface LayoutNode {
  id: string;
  x: number;
  y: number;
  w?: number;
  h?: number;
  label?: string;
  agent?: string;
  kind?: "agent" | "tool" | "guard" | "gate";
  tools?: string[];
  role?: string;
}

interface LayoutEdge {
  from: string;
  to: string;
  conditional?: boolean;
  label?: string;
}

const NODE_W = 190;
const NODE_H = 74;

const PROSPECT_LAYOUT: { width: number; height: number; nodes: LayoutNode[]; edges: LayoutEdge[] } = {
  width: 1120,
  height: 460,
  nodes: [
    { id: "validate_url_ssrf", x: 30, y: 170 },
    { id: "crawl_and_audit_website", x: 260, y: 75 },
    { id: "reuse_existing_audit", x: 260, y: 265 },
    { id: "calculate_opportunity_score", x: 495, y: 170 },
    { id: "summarize_research", x: 720, y: 75 },
    { id: "draft_evidence_outreach", x: 720, y: 265 },
    { id: "check_approval_eligibility", x: 495, y: 365 },
    { id: "create_approval_record", x: 720, y: 365 },
    { id: "human_approval_gate", x: 925, y: 265 },
    { id: "finalize_after_review", x: 925, y: 75 },
    { id: "complete_without_approval", x: 260, y: 365 },
  ],
  edges: [
    { from: "validate_url_ssrf", to: "crawl_and_audit_website", conditional: true, label: "crawl" },
    { from: "validate_url_ssrf", to: "reuse_existing_audit", conditional: true, label: "reuse" },
    { from: "crawl_and_audit_website", to: "calculate_opportunity_score" },
    { from: "reuse_existing_audit", to: "calculate_opportunity_score" },
    { from: "calculate_opportunity_score", to: "summarize_research" },
    { from: "summarize_research", to: "draft_evidence_outreach" },
    { from: "draft_evidence_outreach", to: "check_approval_eligibility" },
    { from: "check_approval_eligibility", to: "create_approval_record", conditional: true, label: "approve" },
    { from: "check_approval_eligibility", to: "complete_without_approval", conditional: true, label: "skip" },
    { from: "create_approval_record", to: "human_approval_gate" },
    { from: "human_approval_gate", to: "finalize_after_review" },
  ],
};

const DISCOVERY_LAYOUT: { width: number; height: number; nodes: LayoutNode[]; edges: LayoutEdge[] } = {
  width: 980,
  height: 290,
  nodes: [
    { id: "plan_icp", x: 25, y: 100 },
    { id: "run_selected_providers", x: 255, y: 100 },
    { id: "check_coverage", x: 485, y: 100 },
    { id: "fallback_ddgs_search", x: 605, y: 205 },
    { id: "dedupe_and_rank", x: 755, y: 100 },
  ],
  edges: [
    { from: "plan_icp", to: "run_selected_providers" },
    { from: "run_selected_providers", to: "check_coverage" },
    { from: "check_coverage", to: "fallback_ddgs_search", conditional: true, label: "sparse" },
    { from: "check_coverage", to: "dedupe_and_rank", conditional: true, label: "ok" },
    { from: "fallback_ddgs_search", to: "dedupe_and_rank" },
  ],
};

const SYSTEM_LAYOUT: { width: number; height: number; nodes: LayoutNode[]; edges: LayoutEdge[] } = {
  width: 1080,
  height: 360,
  nodes: [
    { id: "agent_1_market", x: 25, y: 55, label: "Agent 1 · Market Researcher", agent: "LangGraph", kind: "agent", tools: ["openai"], role: "Turns a plain-language goal into target cities, industries, and search queries." },
    { id: "agent_2_discovery", x: 280, y: 55, label: "Agent 2 · Discovery Graph", agent: "LangGraph Subgraph", kind: "tool", tools: ["exa", "apify", "openstreetmap", "ddgs"], role: "Multi-provider fan-out with automatic DuckDuckGo fallback and deduplication." },
    { id: "agent_3_auditor", x: 535, y: 55, label: "Agent 3 · Website Auditor", agent: "Crawl4AI + Lighthouse", kind: "tool", tools: ["crawl4ai", "pagespeed", "httpx"], role: "WAF/placeholder checks, Core Web Vitals, SEO/A11y, and contact extraction." },
    { id: "agent_4_5_intel", x: 790, y: 55, label: "Agents 4–5 · Score & Draft", agent: "LangGraph Pipeline", kind: "agent", tools: ["openai", "postgres"], role: "Weighted opportunity scoring, deep research dossier, and grounded email draft." },
    { id: "gate_human", x: 790, y: 225, label: "Agent 6 · Approval Gate", agent: "LangGraph interrupt()", kind: "gate", tools: ["postgres_checkpointer"], role: "Pauses persistently in Neon until a human approves or edits the exact content hash." },
    { id: "email_resend", x: 535, y: 225, label: "Outbound & Svix Webhooks", agent: "OutboundPolicyService", kind: "guard", tools: ["resend"], role: "Sends approved messages once, enforces suppression, and captures replies/bounces." },
    { id: "agent_7_reply", x: 280, y: 225, label: "Agent 7 · Reply Intelligence", agent: "Deterministic + LLM", kind: "agent", tools: ["openai"], role: "Immediate opt-out detection + intent classification for inbound responses." },
    { id: "agent_8_crm", x: 25, y: 225, label: "Agent 8 · Sales Qualifier", agent: "CRM Pipeline", kind: "agent", tools: ["openai", "postgres"], role: "Extracts real commercial signals and promotes qualified leads into Opportunities." },
  ],
  edges: [
    { from: "agent_1_market", to: "agent_2_discovery" },
    { from: "agent_2_discovery", to: "agent_3_auditor" },
    { from: "agent_3_auditor", to: "agent_4_5_intel" },
    { from: "agent_4_5_intel", to: "gate_human", conditional: true, label: "interrupt()" },
    { from: "gate_human", to: "email_resend", label: "approved" },
    { from: "email_resend", to: "agent_7_reply", label: "reply" },
    { from: "agent_7_reply", to: "agent_8_crm", conditional: true, label: "interested" },
  ],
};

function kindStyle(kind?: string) {
  switch (kind) {
    case "agent":
      return { Icon: Bot, badge: "Agent", color: "text-emerald-500 bg-emerald-500/15 border-emerald-500/30" };
    case "tool":
      return { Icon: Wrench, badge: "Tool", color: "text-sky-400 bg-sky-500/15 border-sky-500/30" };
    case "gate":
      return { Icon: UserCheck, badge: "Gate", color: "text-amber-400 bg-amber-500/15 border-amber-500/30" };
    case "guard":
      return { Icon: ShieldCheck, badge: "Guard", color: "text-violet-400 bg-violet-500/15 border-violet-500/30" };
    default:
      return { Icon: Cpu, badge: "Node", color: "text-slate-400 bg-slate-500/15 border-slate-500/30" };
  }
}

function statusColor(status?: string) {
  if (status === "completed") return "#10b981";
  if (status === "running") return "#38bdf8";
  if (status === "waiting_approval") return "#f59e0b";
  if (status === "failed") return "#f43f5e";
  return "#64748b";
}

function buildEdgePath(from: LayoutNode, to: LayoutNode): { d: string; mx: number; my: number } {
  const fx = from.x + NODE_W / 2;
  const fy = from.y + NODE_H / 2;
  const tx = to.x + NODE_W / 2;
  const ty = to.y + NODE_H / 2;

  // Pick left/right vs top/bottom anchors cleanly based on relative positions
  let sx = fx;
  let sy = fy;
  let ex = tx;
  let ey = ty;

  if (Math.abs(tx - fx) >= Math.abs(ty - fy)) {
    if (tx > fx) {
      sx = from.x + NODE_W;
      ex = to.x;
    } else {
      sx = from.x;
      ex = to.x + NODE_W;
    }
    const dx = Math.max(40, Math.abs(ex - sx) * 0.45);
    const c1x = tx > fx ? sx + dx : sx - dx;
    const c2x = tx > fx ? ex - dx : ex + dx;
    return {
      d: `M ${sx} ${sy} C ${c1x} ${sy}, ${c2x} ${ey}, ${ex} ${ey}`,
      mx: (sx + ex) / 2,
      my: (sy + ey) / 2 - 8,
    };
  }

  if (ty > fy) {
    sy = from.y + NODE_H;
    ey = to.y;
  } else {
    sy = from.y;
    ey = to.y + NODE_H;
  }
  const dy = Math.max(30, Math.abs(ey - sy) * 0.45);
  const c1y = ty > fy ? sy + dy : sy - dy;
  const c2y = ty > fy ? ey - dy : ey + dy;
  return {
    d: `M ${sx} ${sy} C ${sx} ${c1y}, ${ex} ${c2y}, ${ex} ${ey}`,
    mx: (sx + ex) / 2 + 18,
    my: (sy + ey) / 2,
  };
}

export function LangGraphLiveCanvas({
  graph,
  runs,
  selectedRunId,
  onSelectRun,
  livePolling,
  onTogglePolling,
  onRefresh,
  lastUpdated,
}: {
  graph: any;
  runs: any[];
  selectedRunId: string | null;
  onSelectRun: (id: string) => void;
  livePolling: boolean;
  onTogglePolling: () => void;
  onRefresh: () => void;
  lastUpdated: string;
}) {
  const [view, setView] = useState<ViewMode>("prospect");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const nodeMeta: Record<string, any> = graph?.node_metadata || {};
  const recentMetrics: Record<string, any> = graph?.recent_metrics || {};
  const liveTools: any[] = graph?.live_tools || [];
  const counts = graph?.summary_counts || { total_runs: 0, running: 0, waiting_approval: 0 };

  const selectedRun = useMemo(
    () => runs.find((r) => r.id === selectedRunId) || runs[0] || null,
    [runs, selectedRunId]
  );

  const runStepsByNode = useMemo(() => {
    const map: Record<string, any> = {};
    for (const s of selectedRun?.steps || []) {
      map[s.node_name] = s;
    }
    return map;
  }, [selectedRun]);

  const layout = view === "prospect" ? PROSPECT_LAYOUT : view === "discovery" ? DISCOVERY_LAYOUT : SYSTEM_LAYOUT;
  const nodeMap = useMemo(() => {
    const m: Record<string, LayoutNode> = {};
    for (const n of layout.nodes) m[n.id] = n;
    return m;
  }, [layout]);

  const activeNodeSet = useMemo(() => {
    const set = new Set<string>(Object.keys(runStepsByNode));
    if (selectedRun?.current_node) set.add(selectedRun.current_node);
    return set;
  }, [runStepsByNode, selectedRun]);

  const inspectedNode = selectedNodeId ? nodeMap[selectedNodeId] : null;
  const inspectedMeta = selectedNodeId ? nodeMeta[selectedNodeId] || inspectedNode : null;
  const inspectedMetric = selectedNodeId ? recentMetrics[selectedNodeId] : null;
  const inspectedStep = selectedNodeId ? runStepsByNode[selectedNodeId] : null;

  return (
    <div className="card p-4 sm:p-5 mb-5 space-y-4">
      {/* Header + Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold text-slate-900">Live LangGraph Execution View</h2>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-[10px] font-semibold text-emerald-500">
              <span className={`h-1.5 w-1.5 rounded-full bg-emerald-500 ${livePolling ? "animate-pulse" : ""}`} />
              {livePolling ? "LIVE · 5s" : "PAUSED"}
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-0.5">
            Checkpointer: <span className="font-mono text-emerald-600">{graph?.checkpointer || "postgres"}</span> ·{" "}
            {counts.total_runs} runs · {counts.running} running · {counts.waiting_approval} paused at human gate
            {lastUpdated ? ` · Updated ${lastUpdated}` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-xl bg-slate-100 p-0.5 text-xs">
            {[
              { id: "prospect", label: "Prospect Pipeline (11)" },
              { id: "discovery", label: "Discovery Graph (5)" },
              { id: "system", label: "All Agents (8)" },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => {
                  setView(tab.id as ViewMode);
                  setSelectedNodeId(null);
                }}
                className={`px-2.5 py-1.5 rounded-lg font-medium transition-colors ${
                  view === tab.id ? "bg-white text-emerald-600 shadow-sm" : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={onTogglePolling}
            className="btn-secondary text-xs py-1.5 px-2.5"
            title={livePolling ? "Pause live polling" : "Resume 5s live polling"}
          >
            {livePolling ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
            {livePolling ? "Pause" : "Resume"}
          </button>
          <button
            type="button"
            onClick={onRefresh}
            className="btn-secondary text-xs py-1.5 px-2.5"
            title="Refresh graph & traces now"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Run Replay Selector */}
      {runs.length > 0 && view === "prospect" && (
        <div className="flex items-center gap-2 overflow-x-auto pb-1">
          <span className="text-[10px] font-semibold uppercase text-slate-500 shrink-0">Trace run:</span>
          {runs.slice(0, 6).map((r) => {
            const active = selectedRun?.id === r.id;
            return (
              <button
                key={r.id}
                type="button"
                onClick={() => onSelectRun(r.id)}
                className={`shrink-0 inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                  active
                    ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-500"
                    : "border-slate-200 bg-white text-slate-600 hover:border-emerald-400/50"
                }`}
              >
                <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: statusColor(r.status) }} />
                <span className="max-w-[150px] truncate">{r.lead_name || formatLabel(r.workflow_name)}</span>
                <span className="opacity-60">· {(r.steps || []).length} steps</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Interactive SVG Canvas */}
      <div
        className="relative rounded-2xl border overflow-x-auto"
        style={{
          borderColor: "var(--border-light)",
          background:
            "radial-gradient(circle at 1px 1px, rgba(148, 163, 184, 0.18) 1px, transparent 0)",
          backgroundSize: "22px 22px",
        }}
      >
        <svg
          width={layout.width}
          height={layout.height}
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          className="block min-w-[920px]"
        >
          <defs>
            <marker id="arrow-muted" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b" />
            </marker>
            <marker id="arrow-active" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#10b981" />
            </marker>
            <marker id="arrow-cond" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#f59e0b" />
            </marker>
          </defs>

          {/* Edges */}
          {layout.edges.map((edge, idx) => {
            const from = nodeMap[edge.from];
            const to = nodeMap[edge.to];
            if (!from || !to) return null;
            const { d, mx, my } = buildEdgePath(from, to);
            const isActivePath =
              view === "prospect" && activeNodeSet.has(edge.from) && activeNodeSet.has(edge.to);
            const stroke = isActivePath ? "#10b981" : edge.conditional ? "#f59e0b" : "#64748b";
            const marker = isActivePath ? "url(#arrow-active)" : edge.conditional ? "url(#arrow-cond)" : "url(#arrow-muted)";
            return (
              <g key={`${edge.from}-${edge.to}-${idx}`}>
                <path
                  d={d}
                  fill="none"
                  stroke={stroke}
                  strokeOpacity={isActivePath ? 0.95 : 0.45}
                  strokeWidth={isActivePath ? 2.4 : 1.5}
                  strokeDasharray={edge.conditional ? "6 4" : undefined}
                  markerEnd={marker}
                >
                  {isActivePath && (
                    <animate
                      attributeName="stroke-dashoffset"
                      from="20"
                      to="0"
                      dur="1.4s"
                      repeatCount="indefinite"
                    />
                  )}
                </path>
                {edge.label && (
                  <text
                    x={mx}
                    y={my}
                    textAnchor="middle"
                    fontSize="10"
                    fontWeight="600"
                    fill={isActivePath ? "#10b981" : edge.conditional ? "#f59e0b" : "#94a3b8"}
                  >
                    {edge.label}
                  </text>
                )}
              </g>
            );
          })}

          {/* Nodes */}
          {layout.nodes.map((n) => {
            const meta = nodeMeta[n.id] || n;
            const step = runStepsByNode[n.id];
            const metric = recentMetrics[n.id];
            const { Icon, badge, color } = kindStyle(meta.kind);
            const st = step?.status || metric?.last_status || (view === "system" ? "completed" : "idle");
            const dotColor = statusColor(st);
            const isSelected = selectedNodeId === n.id;
            const wasInRun = view === "prospect" && activeNodeSet.has(n.id);
            const tools: string[] = meta.tools || [];

            return (
              <foreignObject key={n.id} x={n.x} y={n.y} width={NODE_W} height={NODE_H}>
                <button
                  type="button"
                  onClick={() => setSelectedNodeId(isSelected ? null : n.id)}
                  style={{
                    backgroundColor: "var(--card)",
                    borderColor: isSelected
                      ? "#10b981"
                      : wasInRun
                      ? "rgba(16, 185, 129, 0.55)"
                      : "var(--border-light)",
                    color: "var(--ink)",
                  }}
                  className={`w-full h-full rounded-xl border p-2.5 text-left flex flex-col justify-between transition-all shadow-sm hover:border-emerald-400 ${
                    isSelected ? "ring-2 ring-emerald-500/40" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[9px] font-bold uppercase ${color}`}>
                      <Icon className="h-2.5 w-2.5" />
                      {badge}
                    </span>
                    <div className="flex items-center gap-1.5">
                      {(step?.execution_time_ms != null || (metric?.avg_ms || 0) > 0) && (
                        <span className="text-[9px] font-mono opacity-60 tabular-nums">
                          {step?.execution_time_ms ?? metric?.avg_ms}ms
                        </span>
                      )}
                      <span
                        className={`h-2 w-2 rounded-full ${st === "running" || st === "waiting_approval" ? "animate-pulse" : ""}`}
                        style={{ backgroundColor: dotColor }}
                        title={formatLabel(st)}
                      />
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="text-[11px] font-semibold leading-tight truncate">
                      {meta.label || formatLabel(n.id)}
                    </div>
                    <div className="flex items-center gap-1 mt-0.5 overflow-hidden">
                      {tools.slice(0, 3).map((t) => (
                        <span
                          key={t}
                          className="text-[8.5px] font-mono px-1 rounded bg-slate-500/15 opacity-75 truncate"
                        >
                          {t}
                        </span>
                      ))}
                    </div>
                  </div>
                </button>
              </foreignObject>
            );
          })}
        </svg>
      </div>

      {/* Node Inspector Drawer */}
      {inspectedNode && inspectedMeta && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3.5 text-xs space-y-2">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="font-semibold text-sm text-slate-900">
                {inspectedMeta.label || formatLabel(inspectedNode.id)}
                <span className="ml-2 font-mono text-[11px] text-slate-500">{inspectedNode.id}</span>
              </div>
              <p className="text-slate-600 mt-0.5">{inspectedMeta.agent} — {inspectedMeta.role}</p>
            </div>
            <button type="button" onClick={() => setSelectedNodeId(null)} className="text-slate-400 hover:text-slate-700 p-1">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="flex flex-wrap gap-3 text-[11px] text-slate-600 pt-1 border-t border-emerald-500/20">
            <span>Tools: <span className="font-mono text-slate-900">{(inspectedMeta.tools || []).join(", ") || "—"}</span></span>
            {inspectedMetric && (
              <>
                <span>Total runs: <strong className="text-slate-900 tabular-nums">{inspectedMetric.runs_count}</strong></span>
                <span>Avg latency: <strong className="text-slate-900 tabular-nums">{inspectedMetric.avg_ms} ms</strong></span>
                <span>Last status: <strong className="text-slate-900">{formatLabel(inspectedMetric.last_status)}</strong></span>
              </>
            )}
          </div>
          {inspectedStep && (
            <div className="rounded-lg bg-slate-900/5 border border-slate-200 p-2.5 font-mono text-[11px] space-y-1">
              <div>Selected run step: <strong>{inspectedStep.status}</strong> · {inspectedStep.execution_time_ms} ms</div>
              {inspectedStep.output_summary && (
                <div className="text-slate-600 break-all">Output: {JSON.stringify(inspectedStep.output_summary)}</div>
              )}
              {inspectedStep.error_message && (
                <div className="text-rose-600">Error: {inspectedStep.error_message}</div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Real Connected Tools Strip */}
      <div>
        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500 mb-2 flex items-center gap-1.5">
          <Database className="h-3 w-3" /> Real Connected Tools & Runtime Integrations
        </div>
        <div className="flex flex-wrap gap-2">
          {liveTools.map((tool) => {
            const cls =
              tool.status === "live"
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600"
                : tool.status === "actions_only"
                ? "border-amber-500/30 bg-amber-500/10 text-amber-600"
                : "border-slate-200 bg-slate-100 text-slate-500";
            return (
              <span key={tool.id} className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${cls}`}>
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    tool.status === "live" ? "bg-emerald-500" : tool.status === "actions_only" ? "bg-amber-500" : "bg-slate-400"
                  }`}
                />
                <span>{tool.label}</span>
                <span className="opacity-60 text-[10px]">
                  {tool.status === "actions_only" ? "(GH Actions)" : tool.status === "off" ? "(off)" : ""}
                </span>
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}
