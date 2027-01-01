"use client";

import React, { useState } from "react";
import { ArrowRight, Compass, Globe, TrendingUp } from "lucide-react";

export interface JourneyNode {
  id: string;
  name: string;
  path: string;
  stage: "entry" | "exploration" | "evaluation" | "conversion";
  category: "core" | "school_erp" | "services" | "resources" | "conversion";
  visits: number;
  inflow: number;
  outflow: number;
  dropoffs: number;
}

export interface JourneyLink {
  source: string;
  target: string;
  weight: number;
  percentage: number;
}

export interface UserJourneyData {
  nodes: JourneyNode[];
  links: JourneyLink[];
  total_journeys: number;
  top_paths_summary: { from: string; to: string; count: number; pct: number }[];
  acquisition_channels: { name: string; count: number; pct: number }[];
}

const NODE_COORDS: Record<string, { x: number; y: number; color: string }> = {
  home: { x: 100, y: 340, color: "#059669" },
  industries: { x: 100, y: 500, color: "#0d9488" },
  "school-erp": { x: 400, y: 70, color: "#0284c7" },
  "agentic-school-erp": { x: 400, y: 155, color: "#2563eb" },
  "attendance-management": { x: 400, y: 240, color: "#1d4ed8" },
  "examination-management": { x: 400, y: 325, color: "#4338ca" },
  "school-fee-management": { x: 400, y: 410, color: "#4f46e5" },
  "parent-app": { x: 400, y: 495, color: "#6366f1" },
  "principal-dashboard": { x: 400, y: 580, color: "#0ea5e9" },
  "school-india": { x: 400, y: 665, color: "#0369a1" },
  services: { x: 720, y: 165, color: "#0d9488" },
  "healthcare-dev": { x: 720, y: 300, color: "#0891b2" },
  products: { x: 720, y: 440, color: "#0f766e" },
  producthealth: { x: 720, y: 580, color: "#0284c7" },
  blog: { x: 1040, y: 100, color: "#7c3aed" },
  "compare-manual": { x: 1040, y: 205, color: "#9333ea" },
  "compare-traditional": { x: 1040, y: 310, color: "#6d28d9" },
  "guide-what-is": { x: 1040, y: 420, color: "#8b5cf6" },
  "guide-ai-changes": { x: 1040, y: 525, color: "#7e22ce" },
  "guide-choose": { x: 1040, y: 625, color: "#5b21b6" },
  contact: { x: 1320, y: 370, color: "#059669" },
};

type FilterCategory = "all" | "active" | "school_erp" | "services" | "resources";

export function UserJourneyMap({ data }: { data: UserJourneyData }) {
  const [filter, setFilter] = useState<FilterCategory>("all");
  const [focusId, setFocusId] = useState<string | null>(null);

  const visibleNodes = data.nodes.filter((n) => {
    if (filter === "all") return true;
    if (filter === "active") return n.visits > 0 || n.inflow > 0 || n.outflow > 0;
    return n.category === filter || n.id === "home" || n.id === "contact";
  });
  const visibleIds = new Set(visibleNodes.map((n) => n.id));
  const visibleLinks = data.links.filter((l) => visibleIds.has(l.source) && visibleIds.has(l.target));
  const maxWeight = Math.max(1, ...data.links.map((l) => l.weight));
  const focusedNode = focusId ? data.nodes.find((n) => n.id === focusId) : null;

  const tabs: { key: FilterCategory; label: string }[] = [
    { key: "all", label: `All Pages (${data.nodes.length})` },
    { key: "active", label: "Active Only" },
    { key: "school_erp", label: "School ERP" },
    { key: "services", label: "Services" },
    { key: "resources", label: "Guides & Blog" },
  ];

  return (
    <div className="card p-5 space-y-5">
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 border-b border-slate-100 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Compass className="h-4 w-4 text-brand-700" />
            <h2 className="text-sm font-semibold text-slate-900">
              User Navigation Flow & Journey Map ({data.nodes.length} Pages)
            </h2>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Interactive flow across AKA-Innovations pages ({data.total_journeys} recorded transitions). Hover a page to highlight connected paths.
          </p>
        </div>
        <div className="flex flex-wrap gap-1 bg-slate-100 p-1 rounded-lg text-xs">
          {tabs.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setFilter(t.key)}
              className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                filter === t.key ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-slate-50/70">
        <svg viewBox="0 0 1440 730" className="w-full min-w-[780px] h-[420px]" role="img" aria-label="User navigation journey flow map">
          {/* Stage column headers */}
          <text x="100" y="30" textAnchor="middle" className="fill-slate-600 dark-label text-[11px] font-semibold uppercase">Entry</text>
          <text x="400" y="30" textAnchor="middle" className="fill-slate-600 dark-label text-[11px] font-semibold uppercase">School ERP Suite</text>
          <text x="720" y="30" textAnchor="middle" className="fill-slate-600 dark-label text-[11px] font-semibold uppercase">Services & Products</text>
          <text x="1040" y="30" textAnchor="middle" className="fill-slate-600 dark-label text-[11px] font-semibold uppercase">Guides & Blog</text>
          <text x="1320" y="30" textAnchor="middle" className="fill-emerald-600 text-[11px] font-semibold uppercase">Conversion</text>

          {/* Transition curves */}
          {visibleLinks.map((lnk) => {
            const s = NODE_COORDS[lnk.source];
            const t = NODE_COORDS[lnk.target];
            if (!s || !t) return null;
            const midX = (s.x + t.x) / 2;
            const d = `M ${s.x + 80} ${s.y} C ${midX} ${s.y}, ${midX} ${t.y}, ${t.x - 80} ${t.y}`;
            const isActive = !focusId || lnk.source === focusId || lnk.target === focusId;
            const strokeWidth = 1.5 + (lnk.weight / maxWeight) * 6;
            return (
              <path
                key={`${lnk.source}->${lnk.target}`}
                d={d}
                fill="none"
                stroke={s.color}
                strokeWidth={strokeWidth}
                strokeOpacity={isActive ? 0.55 : 0.08}
                strokeLinecap="round"
              />
            );
          })}

          {/* Nodes */}
          {visibleNodes.map((n) => {
            const c = NODE_COORDS[n.id];
            if (!c) return null;
            const isActive = !focusId || focusId === n.id || visibleLinks.some((l) => (l.source === focusId && l.target === n.id) || (l.target === focusId && l.source === n.id));
            return (
              <g
                key={n.id}
                role="button"
                tabIndex={0}
                aria-label={`${n.name}: ${n.visits} views, ${n.inflow} in, ${n.outflow} out`}
                transform={`translate(${c.x - 80}, ${c.y - 24})`}
                opacity={isActive ? 1 : 0.25}
                className="cursor-pointer transition-opacity focus:outline-none"
                onMouseEnter={() => setFocusId(n.id)}
                onMouseLeave={() => setFocusId(null)}
                onFocus={() => setFocusId(n.id)}
                onBlur={() => setFocusId(null)}
                onClick={() => setFocusId((cur) => (cur === n.id ? null : n.id))}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setFocusId((cur) => (cur === n.id ? null : n.id));
                  }
                }}
              >
                <rect
                  width="160"
                  height="48"
                  rx="8"
                  style={{ fill: "var(--card)" }}
                  stroke={focusId === n.id ? c.color : "#94a3b8"}
                  strokeWidth={focusId === n.id ? 2 : 1}
                />
                <rect width="4" height="48" rx="2" fill={c.color} />
                <text x="12" y="20" style={{ fill: "var(--ink)" }} className="text-[11px] font-semibold">
                  {n.name.length > 20 ? `${n.name.slice(0, 19)}…` : n.name}
                </text>
                <text x="12" y="36" style={{ fill: "var(--ink-light)" }} className="text-[10px]">
                  {n.visits} views · in {n.inflow} / out {n.outflow}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {focusedNode && (
        <div className="rounded-lg border border-brand-100 bg-brand-50/50 px-4 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2">
          <div>
            <span className="font-semibold text-slate-900">{focusedNode.name}</span>
            <span className="text-slate-500 ml-2 font-mono">{focusedNode.path}</span>
          </div>
          <div className="flex gap-4 text-slate-700 tabular-nums">
            <span>Visits: <strong>{focusedNode.visits}</strong></span>
            <span>Inflow: <strong>{focusedNode.inflow}</strong></span>
            <span>Outflow: <strong>{focusedNode.outflow}</strong></span>
            <span>Drop-offs: <strong>{focusedNode.dropoffs}</strong></span>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-2 border-t border-slate-100">
        <div>
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2.5">
            <TrendingUp className="h-3.5 w-3.5 text-brand-700" /> Top Navigation Paths
          </div>
          {data.top_paths_summary.length === 0 ? (
            <p className="text-xs text-slate-500">No multi-page transitions recorded yet.</p>
          ) : (
            <div className="space-y-1.5">
              {data.top_paths_summary.map((p, i) => (
                <div key={i} className="flex items-center justify-between text-xs rounded bg-slate-50 px-3 py-1.5">
                  <div className="flex items-center gap-1.5 text-slate-700 truncate">
                    <span className="font-medium text-slate-900">{p.from}</span>
                    <ArrowRight className="h-3 w-3 text-slate-400 shrink-0" />
                    <span className="font-medium text-slate-900">{p.to}</span>
                  </div>
                  <span className="tabular-nums font-semibold text-brand-700 ml-2">{p.count} ({p.pct}%)</span>
                </div>
              ))}
            </div>
          )}
        </div>
        <div>
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2.5">
            <Globe className="h-3.5 w-3.5 text-brand-700" /> Acquisition Channels
          </div>
          {data.acquisition_channels.length === 0 ? (
            <p className="text-xs text-slate-500">No channel telemetry recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {data.acquisition_channels.map((ch) => (
                <div key={ch.name}>
                  <div className="flex justify-between text-xs mb-1">
                    <span className="font-medium text-slate-700 capitalize">{ch.name}</span>
                    <span className="tabular-nums text-slate-900 font-semibold">{ch.count} ({ch.pct}%)</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden">
                    <div className="h-full bg-brand-700 rounded-full" style={{ width: `${Math.max(4, ch.pct)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
