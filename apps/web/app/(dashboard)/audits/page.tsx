"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function AuditsPage() {
  const [audits, setAudits] = useState<any[]>([]);

  useEffect(() => {
    apiFetch<any[]>("/audits").then(setAudits).catch(() => {});
  }, []);

  return (
    <div>
      <PageHeader
        title="Website Auditor"
        description="Evidence-backed technical, SEO, mobile, conversion, and accessibility inspections with SSRF protection."
      />

      <div className="card overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
            <tr>
              <th className="px-4 py-2.5">Business</th>
              <th className="px-4 py-2.5">Target URL</th>
              <th className="px-4 py-2.5 text-right">Score</th>
              <th className="px-4 py-2.5 text-right">Findings</th>
              <th className="px-4 py-2.5">SSL</th>
              <th className="px-4 py-2.5">Recommended Service</th>
              <th className="px-4 py-2.5">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {audits.map((a) => (
              <tr key={a.id} className="hover:bg-slate-50">
                <td className="px-4 py-2.5 font-medium text-slate-900">
                  <Link href={`/audits/${a.id}`} className="hover:text-brand-700">{a.business_name}</Link>
                </td>
                <td className="px-4 py-2.5 text-slate-600 truncate max-w-[220px]">{a.target_url}</td>
                <td className="px-4 py-2.5 text-right font-semibold tabular-nums">{a.overall_score ?? "—"}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{a.finding_count}</td>
                <td className="px-4 py-2.5">{a.has_ssl ? "HTTPS" : "HTTP"}</td>
                <td className="px-4 py-2.5 text-slate-600 truncate max-w-[240px]">{a.recommended_service}</td>
                <td className="px-4 py-2.5"><StatusBadge value={a.status} /></td>
              </tr>
            ))}
            {audits.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">No audits yet. Open a prospect to run an audit.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
