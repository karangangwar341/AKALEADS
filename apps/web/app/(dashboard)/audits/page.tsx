"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useInfiniteQuery } from "@tanstack/react-query";
import { apiFetchWithMeta } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { TimeRangeFilter } from "@/components/ui/time-range-filter";
import { InfiniteScrollSentinel } from "@/components/ui/infinite-scroll-sentinel";

const AUDITS_PAGE_SIZE = 20;

export default function AuditsPage() {
  const [status, setStatus] = useState("");
  const [days, setDays] = useState("");

  const queryStr = (() => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    if (days) q.set("days", days);
    return q.toString();
  })();

  const {
    data: auditPages,
    isLoading,
    isFetchingNextPage,
    hasNextPage,
    fetchNextPage,
  } = useInfiniteQuery({
    queryKey: ["audits", queryStr],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const qs = new URLSearchParams(queryStr);
      qs.set("limit", String(AUDITS_PAGE_SIZE));
      qs.set("offset", String(pageParam));
      return apiFetchWithMeta<any[]>(`/audits?${qs.toString()}`);
    },
    getNextPageParam: (lastPage, allPages) => {
      if (!lastPage.meta?.has_more) return undefined;
      return allPages.reduce((sum, p) => sum + (p.data?.length || 0), 0);
    },
  });

  const audits = useMemo(() => {
    const seen = new Set<string>();
    const merged: any[] = [];
    for (const page of auditPages?.pages || []) {
      for (const item of page.data || []) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          merged.push(item);
        }
      }
    }
    return merged;
  }, [auditPages]);

  const totalAudits = auditPages?.pages?.[0]?.meta?.total;

  return (
    <div>
      <PageHeader
        title="Website Auditor"
        description="Evidence-backed technical, SEO, mobile, conversion, and accessibility inspections with SSRF protection."
      />

      <div className="card p-3 mb-4 flex flex-wrap items-center gap-2">
        <CustomSelect
          className="min-w-[160px] max-w-[190px]"
          value={status}
          onChange={setStatus}
          placeholder="All statuses"
          options={[
            { value: "", label: "All statuses" },
            { value: "completed", label: "Completed" },
            { value: "running", label: "Running" },
            { value: "pending", label: "Pending" },
            { value: "failed", label: "Failed" },
          ]}
        />
        <TimeRangeFilter value={days} onChange={setDays} ariaLabel="Filter audits by time range" />
      </div>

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
            {isLoading && audits.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">Loading audits…</td></tr>
            )}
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
            {!isLoading && audits.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">No audits match the current filters.</td></tr>
            )}
          </tbody>
        </table>
        <InfiniteScrollSentinel
          loaded={audits.length}
          total={totalAudits}
          hasMore={Boolean(hasNextPage)}
          isLoading={isLoading}
          isFetchingMore={isFetchingNextPage}
          onLoadMore={() => fetchNextPage()}
          itemLabel="audits"
          className="border-t border-slate-100"
        />
      </div>
    </div>
  );
}
