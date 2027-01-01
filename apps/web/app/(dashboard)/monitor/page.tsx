"use client";

import { useEffect, useState } from "react";
import { Activity, AlertTriangle, Layers, ShieldOff } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { KPICard, PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function MonitorPage() {
  const [data, setData] = useState<any>(null);

  useEffect(() => {
    apiFetch("/system/monitor").then(setData).catch(() => {});
  }, []);

  if (!data) return <div className="text-sm text-muted">Loading system status...</div>;

  return (
    <div className="space-y-6">
      <PageHeader
        title="System Monitor"
        description="API health, queue depth, worker execution status, and immutable audit logs."
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KPICard label="API Status" value={(data.api_status || "healthy").toUpperCase()} icon={Activity} />
        <KPICard label="Queue Depth" value={data.queue_depth} icon={Layers} />
        <KPICard label="Failed Jobs" value={data.failed_jobs} icon={AlertTriangle} />
        <KPICard label="Suppressed Contacts" value={data.suppression_count} icon={ShieldOff} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="erp-card overflow-hidden">
          <div className="px-6 py-4 border-b border-border text-base font-bold text-foreground">System Events</div>
          <div className="divide-y divide-border">
            {(data.events || []).map((e: any) => (
              <div key={e.id} className="px-6 py-3.5 text-sm hover:bg-primary/5 transition-colors">
                <div className="flex items-center justify-between text-xs text-muted mb-1">
                  <span className="font-mono font-bold text-primary">{e.component}</span>
                  <span>{new Date(e.created_at).toLocaleString()}</span>
                </div>
                <p className="text-foreground font-medium">{e.message}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="erp-card overflow-hidden">
          <div className="px-6 py-4 border-b border-border text-base font-bold text-foreground">Audit Log</div>
          <div className="divide-y divide-border">
            {(data.audit_logs || []).map((a: any) => (
              <div key={a.id} className="px-6 py-3.5 text-xs flex items-center justify-between gap-2 hover:bg-primary/5 transition-colors">
                <div>
                  <span className="font-mono font-bold text-foreground">{a.action}</span>
                  <span className="text-muted"> by {a.actor_email}</span>
                </div>
                <span className="text-muted whitespace-nowrap">{new Date(a.created_at).toLocaleTimeString()}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
