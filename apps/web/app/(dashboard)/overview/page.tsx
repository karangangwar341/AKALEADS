"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Briefcase,
  CheckSquare,
  Globe,
  Megaphone,
  MessageSquareHeart,
  Users,
} from "lucide-react";
import { apiFetch, formatINR, formatLabel } from "@/lib/api";
import { KPICard, PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function OverviewPage() {
  const overviewQuery = useQuery({
    queryKey: ["overview"],
    queryFn: () => apiFetch("/analytics/overview"),
  });
  const approvalsQuery = useQuery({
    queryKey: ["approvals", "pending"],
    queryFn: () => apiFetch<any[]>("/approvals?status=pending"),
  });
  const runsQuery = useQuery({
    queryKey: ["agents", "runs"],
    queryFn: () => apiFetch<any[]>("/agents/runs"),
  });

  const data = overviewQuery.data;
  const approvals = (approvalsQuery.data || []).slice(0, 5);
  const runs = (runsQuery.data || []).slice(0, 5);
  const error = overviewQuery.error ? (overviewQuery.error as Error).message : "";

  if (error) return <div className="erp-card p-5 text-sm text-rose-600">{error}</div>;
  if (!data) {
    return (
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
        {[...Array(6)].map((_, i) => (
          <div key={i} className="erp-card p-6 h-28 animate-pulse bg-slate-100/60" />
        ))}
      </div>
    );
  }

  const k = data.kpis;
  const kpiCards = [
    { label: "Total Prospects", value: k.total_leads, hint: `${k.qualified_leads} qualified`, icon: Users },
    { label: "Pending Approvals", value: k.pending_approvals, hint: "100% gate enforced", icon: CheckSquare },
    { label: "Active Campaigns", value: k.active_campaigns, hint: `Spend ${formatINR(k.total_cost_inr)}`, icon: Megaphone },
    { label: "Website Audits", value: k.audits_completed, hint: "Evidence-backed", icon: Globe },
    { label: "Positive Replies", value: k.positive_replies, hint: `${k.meetings_booked} meetings booked`, icon: MessageSquareHeart },
    { label: "Pipeline Value", value: formatINR(k.pipeline_value_inr), hint: `${k.opportunities} opportunities`, icon: Briefcase },
  ];

  const statusEntries = Object.entries(data.status_breakdown || {}) as [string, number][];
  const maxCount = Math.max(1, ...statusEntries.map(([, v]) => v));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        description="Operational summary for AKA Innovations healthcare business development."
        actions={
          <Link href="/approvals" className="btn-primary">
            <CheckSquare size={16} />
            Review Approvals ({k.pending_approvals})
          </Link>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {kpiCards.map((c) => (
          <KPICard
            key={c.label}
            label={c.label}
            value={c.value}
            hint={c.hint}
            icon={c.icon}
          />
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="erp-card p-6">
          <h2 className="text-base font-bold text-foreground mb-4">Lead Lifecycle Funnel</h2>
          <div className="space-y-3">
            {statusEntries.map(([st, count]) => (
              <div key={st} className="flex items-center gap-3">
                <div className="w-32 text-xs font-bold uppercase tracking-wider text-muted truncate">
                  {formatLabel(st)}
                </div>
                <div className="flex-1 h-2.5 bg-slate-100 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-primary to-accent rounded-full transition-all duration-500"
                    style={{ width: `${Math.max(6, (count / maxCount) * 100)}%` }}
                  />
                </div>
                <div className="w-8 text-right text-sm font-bold text-foreground tabular-nums">
                  {count}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="erp-card p-6">
          <h2 className="text-base font-bold text-foreground mb-4">Geography & Specialty Coverage</h2>
          <div className="grid grid-cols-2 gap-6">
            <div>
              <div className="text-[10px] font-bold uppercase tracking-widest text-muted mb-3">
                Cities
              </div>
              <div className="space-y-2">
                {(data.city_breakdown || []).map((c: any) => (
                  <div key={c.city} className="flex items-center justify-between text-sm">
                    <span className="text-muted font-medium">{c.city}</span>
                    <span className="font-bold text-foreground tabular-nums">{c.count}</span>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <div className="text-[10px] font-bold uppercase tracking-widest text-muted mb-3">
                Specialties
              </div>
              <div className="space-y-2">
                {(data.specialty_breakdown || []).map((s: any) => (
                  <div key={s.specialty} className="flex items-center justify-between text-sm">
                    <span className="text-muted font-medium">{formatLabel(s.specialty)}</span>
                    <span className="font-bold text-foreground tabular-nums">{s.count}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="erp-card p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-bold text-foreground">Pending Approvals</h2>
            <Link href="/approvals" className="text-xs font-bold uppercase tracking-wider text-primary hover:underline">
              View all
            </Link>
          </div>
          {approvals.length === 0 ? (
            <p className="text-sm text-muted">All outbound drafts have been reviewed.</p>
          ) : (
            <div className="divide-y divide-border">
              {approvals.map((a) => (
                <div key={a.id} className="py-3 flex items-center justify-between gap-3 hover:bg-primary/5 -mx-2 px-2 rounded-xl transition-colors">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-foreground truncate">{a.business_name}</div>
                    <div className="text-xs text-muted truncate mt-0.5">{a.subject}</div>
                  </div>
                  <StatusBadge value={a.status} />
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="erp-card p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-bold text-foreground">Recent Agent Executions</h2>
            <Link href="/agents" className="text-xs font-bold uppercase tracking-wider text-primary hover:underline">
              AI Studio
            </Link>
          </div>
          {runs.length === 0 ? (
            <p className="text-sm text-muted">No workflow executions recorded yet.</p>
          ) : (
            <div className="divide-y divide-border">
              {runs.map((r) => (
                <div key={r.id} className="py-3 flex items-center justify-between gap-3 hover:bg-primary/5 -mx-2 px-2 rounded-xl transition-colors">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-foreground truncate">{formatLabel(r.workflow_name)}</div>
                    <div className="text-xs text-muted mt-0.5">Node: {r.current_node} · {r.total_tokens} tokens</div>
                  </div>
                  <StatusBadge value={r.status} />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
