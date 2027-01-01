"use client";

import { useEffect, useState } from "react";
import { apiFetch, formatINR, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { BarList, Sparkline } from "@/components/analytics/bar-list";
import { UserJourneyMap, type UserJourneyData } from "@/components/analytics/user-journey-map";

export default function AnalyticsPage() {
  const [tab, setTab] = useState<"outbound" | "website">("website");
  const [overview, setOverview] = useState<any>(null);
  const [campaigns, setCampaigns] = useState<any[]>([]);
  const [costs, setCosts] = useState<any>(null);
  const [attribution, setAttribution] = useState<any>(null);

  const [webOverview, setWebOverview] = useState<any>(null);
  const [traffic, setTraffic] = useState<any[]>([]);
  const [breakdowns, setBreakdowns] = useState<any>(null);
  const [journey, setJourney] = useState<UserJourneyData | null>(null);

  useEffect(() => {
    Promise.all([
      apiFetch("/analytics/overview"),
      apiFetch<any[]>("/analytics/campaigns"),
      apiFetch("/analytics/costs"),
      apiFetch("/analytics/attribution").catch(() => null),
      apiFetch("/analytics/web/overview?days=30"),
      apiFetch<any[]>("/analytics/web/traffic?days=14"),
      apiFetch("/analytics/web/breakdowns?days=30"),
      apiFetch<UserJourneyData>("/analytics/web/journey?days=30"),
    ])
      .then(([ov, camp, cs, attr, wOv, tr, brk, jrn]) => {
        setOverview(ov);
        setCampaigns(camp);
        setCosts(cs);
        setAttribution(attr);
        setWebOverview(wOv);
        setTraffic(tr);
        setBreakdowns(brk);
        setJourney(jrn);
      })
      .catch(() => {});
  }, []);

  if (!overview || !webOverview) return <div className="text-sm text-slate-500">Loading unified analytics...</div>;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Unified Analytics"
        description="First-party website telemetry, navigation journeys, outbound campaigns, and AI provider costs."
      />

      <div className="flex gap-1 border-b border-slate-200">
        <button
          onClick={() => setTab("website")}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
            tab === "website" ? "border-brand-700 text-brand-700" : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          Website & Inbound Telemetry
        </button>
        <button
          onClick={() => setTab("outbound")}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
            tab === "outbound" ? "border-brand-700 text-brand-700" : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          Outbound & AI Operations
        </button>
      </div>

      {tab === "website" && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">
            {[
              { label: "Page views (30d)", value: webOverview.page_views },
              { label: "Inbound leads (30d)", value: webOverview.inbound_leads },
              { label: "Conversion rate", value: `${webOverview.conversion_rate}%` },
              { label: "CTA clicks (30d)", value: webOverview.cta_clicks },
              { label: "Contact submissions", value: webOverview.submissions },
              { label: "Outbound clicks", value: webOverview.external_clicks },
            ].map((c) => (
              <div key={c.label} className="card p-4">
                <div className="text-[11px] font-medium text-slate-500 truncate">{c.label}</div>
                <div className="text-2xl font-semibold text-slate-900 mt-1 tabular-nums">{c.value}</div>
              </div>
            ))}
          </div>

          {journey && <UserJourneyMap data={journey} />}

          <div className="card p-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">
              Page Views Trend — Last 14 Days
            </h2>
            <Sparkline data={traffic} />
            <div className="mt-2 flex justify-between text-xs text-slate-400 font-mono">
              <span>{traffic[0]?.date}</span>
              <span>{traffic[traffic.length - 1]?.date}</span>
            </div>
          </div>

          {breakdowns && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Top Visited Pages</h3><BarList items={breakdowns.top_paths} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Inbound Leads by Source</h3><BarList items={breakdowns.sources} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Top Services Explored</h3><BarList items={breakdowns.top_services} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Top Products & ERP Modules</h3><BarList items={breakdowns.top_projects} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Top Technical Articles</h3><BarList items={breakdowns.top_posts} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">CTA Button Conversions</h3><BarList items={breakdowns.cta_breakdown} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Leads by Campaign (UTM)</h3><BarList items={breakdowns.utm_campaigns} /></div>
              <div className="card p-5"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Leads by Requested Discipline</h3><BarList items={breakdowns.leads_by_service} /></div>
            </div>
          )}
        </div>
      )}

      {tab === "outbound" && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="card p-4"><div className="text-xs text-slate-500">Total Prospects</div><div className="text-2xl font-semibold mt-1 tabular-nums">{overview.kpis.total_leads}</div><div className="text-[11px] text-slate-500 mt-0.5">{overview.kpis.inbound_leads} inbound · {overview.kpis.outbound_leads} outbound</div></div>
            <div className="card p-4"><div className="text-xs text-slate-500">Qualified Rate</div><div className="text-2xl font-semibold mt-1 tabular-nums">{overview.kpis.total_leads ? Math.round((overview.kpis.qualified_leads / overview.kpis.total_leads) * 100) : 0}%</div></div>
            <div className="card p-4"><div className="text-xs text-slate-500">Pipeline Value</div><div className="text-2xl font-semibold mt-1 tabular-nums">{formatINR(overview.kpis.pipeline_value_inr)}</div></div>
            <div className="card p-4"><div className="text-xs text-slate-500">Campaign Spend</div><div className="text-2xl font-semibold mt-1 tabular-nums">{formatINR(overview.kpis.total_cost_inr)}</div></div>
          </div>

          {attribution && (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              {[
                { title: "By Discovery Source", rows: attribution.by_source || [] },
                { title: "By Industry / Category", rows: attribution.by_category || [] },
                { title: "By City", rows: attribution.by_city || [] },
              ].map((panel) => (
                <div key={panel.title} className="card overflow-x-auto">
                  <div className="px-4 py-3 border-b border-slate-200 text-xs font-semibold uppercase text-slate-500">
                    {panel.title}
                  </div>
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 border-b border-slate-100 text-slate-500 uppercase">
                      <tr>
                        <th className="px-3 py-2">Segment</th>
                        <th className="px-2 py-2 text-right">Leads</th>
                        <th className="px-2 py-2 text-right">Qual</th>
                        <th className="px-3 py-2 text-right">Avg Audit</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {panel.rows.map((r: any) => (
                        <tr key={r.key}>
                          <td className="px-3 py-2 font-medium text-slate-900">{formatLabel(r.key)}</td>
                          <td className="px-2 py-2 text-right tabular-nums">{r.leads}</td>
                          <td className="px-2 py-2 text-right tabular-nums text-emerald-600">{r.qualified}</td>
                          <td className="px-3 py-2 text-right tabular-nums text-slate-500">{r.avg_audit_score ?? "—"}</td>
                        </tr>
                      ))}
                      {panel.rows.length === 0 && (
                        <tr><td colSpan={4} className="px-3 py-4 text-center text-slate-400">No data yet</td></tr>
                      )}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          )}

          <div className="card overflow-x-auto">
            <div className="px-4 py-3 border-b border-slate-200 text-sm font-semibold text-slate-900">Campaign Budgets</div>
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
                <tr><th className="px-4 py-2.5">Campaign</th><th className="px-4 py-2.5">Status</th><th className="px-4 py-2.5 text-right">Daily Limit</th><th className="px-4 py-2.5 text-right">Spent</th><th className="px-4 py-2.5 text-right">Budget</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {campaigns.map((c) => (
                  <tr key={c.id}>
                    <td className="px-4 py-2.5 font-medium text-slate-900">{c.name}</td>
                    <td className="px-4 py-2.5"><StatusBadge value={c.status} /></td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{c.daily_limit}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatINR(c.spent_inr)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatINR(c.budget_inr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card overflow-x-auto">
            <div className="px-4 py-3 border-b border-slate-200 text-sm font-semibold text-slate-900">Provider Usage Log</div>
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
                <tr><th className="px-4 py-2.5">Provider</th><th className="px-4 py-2.5">Operation</th><th className="px-4 py-2.5 text-right">Units</th><th className="px-4 py-2.5 text-right">Est. Cost</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(costs?.entries || []).map((e: any) => (
                  <tr key={e.id}>
                    <td className="px-4 py-2.5 font-medium">{formatLabel(e.provider_name)}</td>
                    <td className="px-4 py-2.5 text-slate-600">{formatLabel(e.operation)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{e.units_consumed}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatINR(e.estimated_cost)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
