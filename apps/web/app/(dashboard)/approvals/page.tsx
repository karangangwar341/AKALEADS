"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CheckCheck, ExternalLink, Eye, MessageCircle, Send, Sparkles, X } from "lucide-react";
import { apiFetch, apiFetchWithMeta, formatLabel } from "@/lib/api";
import { buildDefaultWhatsAppIntro, buildWhatsAppUrl } from "@/lib/whatsapp";
import { EMAIL_TEMPLATE_PRESETS, applyTemplate } from "@/lib/templates";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { CustomSelect } from "@/components/ui/custom-select";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Banner, ErrorState, type BannerMessage } from "@/components/ui/feedback";
import { TimeRangeFilter } from "@/components/ui/time-range-filter";
import { InfiniteScrollSentinel } from "@/components/ui/infinite-scroll-sentinel";

const APPROVALS_PAGE_SIZE = 20;

export default function ApprovalsPage() {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState("");
  const [channelFilter, setChannelFilter] = useState("");
  const [days, setDays] = useState("");
  const queueScrollRef = useRef<HTMLDivElement>(null);

  const filterKey = (() => {
    const q = new URLSearchParams();
    if (statusFilter) q.set("status", statusFilter);
    if (channelFilter) q.set("channel", channelFilter);
    if (days) q.set("days", days);
    return q.toString();
  })();

  const {
    data: approvalPages,
    isLoading: loading,
    isFetchingNextPage,
    hasNextPage,
    fetchNextPage,
    error: loadError,
    refetch,
  } = useInfiniteQuery({
    queryKey: ["approvals", filterKey],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const qs = new URLSearchParams(filterKey);
      qs.set("limit", String(APPROVALS_PAGE_SIZE));
      qs.set("offset", String(pageParam));
      return apiFetchWithMeta<any[]>(`/approvals?${qs.toString()}`);
    },
    getNextPageParam: (lastPage, allPages) => {
      if (!lastPage.meta?.has_more) return undefined;
      return allPages.reduce((sum, p) => sum + (p.data?.length || 0), 0);
    },
  });

  const items = useMemo(() => {
    const seen = new Set<string>();
    const merged: any[] = [];
    for (const page of approvalPages?.pages || []) {
      for (const item of page.data || []) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          merged.push(item);
        }
      }
    }
    return merged;
  }, [approvalPages]);

  const totalItems = approvalPages?.pages?.[0]?.meta?.total;
  const [selected, setSelected] = useState<any | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<BannerMessage | null>(null);
  const [busyAction, setBusyAction] = useState<"" | "approve" | "reject" | "send" | "bulk" | "redraft">("");
  const [dispatchedIds, setDispatchedIds] = useState<string[]>([]);
  const [confirmReject, setConfirmReject] = useState<null | "single" | "bulk">(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);

  const handleRedraft = async () => {
    if (!selected || selected.status !== "pending" || busyAction) return;
    setMsg(null);
    setBusyAction("redraft");
    try {
      const res = await apiFetch<any>(`/approvals/${selected.id}/redraft`, { method: "POST" });
      setSelected(res);
      setSubject(res.subject);
      setBody(res.body);
      setMsg({
        tone: "success",
        text: `Re-drafted via ${res.model_used || "AI agent"}${res.matched_offering ? ` · Matched: ${res.matched_offering}` : ""}.`,
      });
      await load();
    } catch (e: any) {
      setMsg({ tone: "error", text: e.message || "Could not re-draft message." });
    } finally {
      setBusyAction("");
    }
  };

  const load = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ["approvals"] });
    await queryClient.invalidateQueries({ queryKey: ["overview"] });
  }, [queryClient]);

  const pick = useCallback((item: any) => {
    setSelected(item);
    setSubject(item.subject);
    setBody(item.body);
    setNote("");
    setTemplateId("");
  }, []);

  useEffect(() => {
    setSelectedIds([]);
    setSelected(null);
  }, [filterKey]);

  useEffect(() => {
    if (items.length > 0 && !selected) {
      pick(items[0]);
    }
  }, [items, selected, pick]);

  const handleApplyTemplate = (tid: string) => {
    setTemplateId(tid);
    const preset = EMAIL_TEMPLATE_PRESETS.find((t) => t.id === tid);
    if (!preset || !selected) return;
    const rendered = applyTemplate(preset, {
      business_name: selected.business_name,
      city: selected.city,
      audit_score: selected.audit_score,
      lcp_ms: selected.lcp_ms,
      recommended_service: selected.recommended_service,
    });
    setSubject(rendered.subject);
    setBody(rendered.body);
    setMsg({ tone: "info", text: `Applied template "${preset.label}". Review before approving.` });
  };

  const handleApprove = useCallback(async () => {
    if (!selected || selected.status !== "pending" || busyAction) return;
    setMsg(null);
    setBusyAction("approve");
    try {
      const res = await apiFetch<any>(`/approvals/${selected.id}/approve`, {
        method: "POST",
        body: JSON.stringify({
          subject,
          body,
          note,
          expected_content_hash: selected.content_hash,
        }),
      });
      setMsg({ tone: "success", text: `Approved (immutable hash ${res.content_hash.slice(0, 12)}). Ready for safe dispatch.` });
      await load();
      setSelected(res);
    } catch (e: any) {
      setMsg({ tone: "error", text: e.message });
    } finally {
      setBusyAction("");
    }
  }, [selected, busyAction, subject, body, note, load]);

  const handleReject = useCallback(async () => {
    if (!selected || selected.status !== "pending" || busyAction) return;
    setConfirmReject(null);
    setMsg(null);
    setBusyAction("reject");
    try {
      const res = await apiFetch<any>(`/approvals/${selected.id}/reject`, {
        method: "POST",
        body: JSON.stringify({ note: note || "Rejected in human review" }),
      });
      setMsg({ tone: "success", text: "Message rejected and recorded in immutable approval log." });
      setSelected(res);
      await load();
    } catch (e: any) {
      setMsg({ tone: "error", text: e.message });
    } finally {
      setBusyAction("");
    }
  }, [selected, busyAction, note, load]);

  const handleBulk = async (action: "approve" | "reject") => {
    if (selectedIds.length === 0 || busyAction) return;
    setConfirmReject(null);
    setMsg(null);
    setBusyAction("bulk");
    try {
      const res = await apiFetch<any>("/approvals/bulk-action", {
        method: "POST",
        body: JSON.stringify({ ids: selectedIds, action, note }),
      });
      const failNote = (res.failed || []).length ? `, ${res.failed.length} failed` : "";
      setMsg({ tone: (res.failed || []).length ? "info" : "success", text: `Bulk ${action}: ${res.succeeded} succeeded${failNote}.` });
      setSelectedIds([]);
      await load();
    } catch (e: any) {
      setMsg({ tone: "error", text: e.message });
    } finally {
      setBusyAction("");
    }
  };

  const handleSend = async () => {
    if (!selected?.message_id || busyAction) return;
    setBusyAction("send");
    try {
      const res = await apiFetch<any>(`/messages/${selected.message_id}/send`, { method: "POST" });
      setDispatchedIds((prev) => [...prev, selected.message_id]);
      setSelected((cur: any) => (cur ? { ...cur, message_status: "sent" } : cur));
      setMsg({ tone: "success", text: `Dispatched via safe adapter (${res.provider_message_id}).` });
      await load();
    } catch (e: any) {
      setMsg({ tone: "error", text: e.message });
    } finally {
      setBusyAction("");
    }
  };

  // Safe modified keyboard shortcuts (WCAG 2.1.4): Alt+J/K navigate, Alt+A approve, Alt+R reject, Alt+E edit
  // Never intercepts Ctrl/Cmd browser shortcuts (e.g. Ctrl+R reload or Cmd+A select all).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || !e.altKey) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (e.target as HTMLElement)?.isContentEditable) return;
      if (items.length === 0) return;
      const curIdx = selected ? items.findIndex((x) => x.id === selected.id) : 0;
      const k = e.key.toLowerCase();
      if (k === "j") {
        e.preventDefault();
        pick(items[Math.min(items.length - 1, curIdx + 1)]);
      } else if (k === "k") {
        e.preventDefault();
        pick(items[Math.max(0, curIdx - 1)]);
      } else if (k === "a" && selected?.status === "pending") {
        e.preventDefault();
        handleApprove();
      } else if (k === "r" && selected?.status === "pending") {
        e.preventDefault();
        setConfirmReject("single");
      } else if (k === "e" && selected?.status === "pending") {
        e.preventDefault();
        bodyRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items, selected, pick, handleApprove]);

  const pendingItems = items.filter((a) => a.status === "pending");
  const toggleCheck = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };
  const toggleAllPending = () => {
    if (selectedIds.length === pendingItems.length) setSelectedIds([]);
    else setSelectedIds(pendingItems.map((p) => p.id));
  };

  const isWhatsAppChannel = selected?.channel === "whatsapp" || String(selected?.recipient_email || "").toLowerCase().startsWith("whatsapp:");
  const whatsappUrl = selected
    ? (isWhatsAppChannel
        ? buildWhatsAppUrl(selected.phone || String(selected.recipient_email || "").replace(/^whatsapp:/i, ""), body || selected.body || "")
        : buildWhatsAppUrl(
            selected.phone,
            buildDefaultWhatsAppIntro({
              businessName: selected.business_name,
              city: selected.city,
              auditScore: selected.audit_score,
              lcpMs: selected.lcp_ms,
              isPlaceholder: Boolean(selected.is_placeholder),
              recommendedService: selected.recommended_service,
            })
          ))
    : null;

  const isDispatched =
    selected?.message_id &&
    (dispatchedIds.includes(selected.message_id) ||
      selected.message_status === "sent" ||
      selected.message_status === "delivered");

  if (loadError) {
    return (
      <div>
        <PageHeader title="Approval Center" description="Review outbound messages before dispatch." />
        <ErrorState message={(loadError as Error).message || "Failed to load approval queue."} onRetry={() => refetch()} />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Approval Center"
        description="100% of initial outreach requires human approval bound to an immutable SHA-256 content hash. Shortcuts: Alt+J/K navigate · Alt+A approve · Alt+R reject · Alt+E edit."
      />

      <Banner message={msg} onDismiss={() => setMsg(null)} className="mb-4" />

      <ConfirmDialog
        open={confirmReject !== null}
        title={confirmReject === "bulk" ? `Reject ${selectedIds.length} outreach drafts?` : "Reject this outreach draft?"}
        description="Rejections are permanently recorded in the immutable approval log and cannot be undone."
        confirmLabel={confirmReject === "bulk" ? "Reject Selected" : "Reject Draft"}
        destructive
        onCancel={() => setConfirmReject(null)}
        onConfirm={() => (confirmReject === "bulk" ? handleBulk("reject") : handleReject())}
      />

      {selectedIds.length > 0 && (
        <div className="mb-4 card px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 bg-brand-50/40 border-teal-200">
          <span className="text-xs font-semibold text-brand-800">
            {selectedIds.length} pending item(s) selected
          </span>
          <div className="flex gap-2">
            <button onClick={() => handleBulk("approve")} disabled={!!busyAction} className="btn-primary text-xs py-1.5 px-3 min-h-[36px]">
              <Check className="h-3.5 w-3.5" aria-hidden="true" /> Bulk Approve
            </button>
            <button onClick={() => setConfirmReject("bulk")} disabled={!!busyAction} className="btn-secondary text-xs py-1.5 px-3 min-h-[36px] text-rose-700 border-rose-200">
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Bulk Reject
            </button>
          </div>
        </div>
      )}

      <div className="card p-3 mb-4 flex flex-wrap items-center gap-2">
        <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
          {[
            { value: "", label: "All" },
            { value: "pending", label: "Pending" },
            { value: "approved", label: "Approved" },
            { value: "rejected", label: "Rejected" },
          ].map((tab) => (
            <button
              key={tab.label}
              type="button"
              onClick={() => setStatusFilter(tab.value)}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                statusFilter === tab.value ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
          {[
            { value: "", label: "All Channels" },
            { value: "email", label: "Email" },
            { value: "whatsapp", label: "WhatsApp" },
          ].map((tab) => (
            <button
              key={tab.label}
              type="button"
              onClick={() => setChannelFilter(tab.value)}
              className={`px-2.5 py-1.5 rounded-md font-medium transition-colors ${
                channelFilter === tab.value ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <TimeRangeFilter value={days} onChange={setDays} ariaLabel="Filter approvals by time range" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div ref={queueScrollRef} className="card divide-y divide-slate-100 h-fit max-h-[70vh] overflow-y-auto">
          <div className="sticky top-0 z-10 bg-white px-4 py-3 flex items-center justify-between gap-2 text-xs font-semibold uppercase text-slate-500">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                aria-label="Select all pending approvals"
                checked={pendingItems.length > 0 && selectedIds.length === pendingItems.length}
                onChange={toggleAllPending}
                disabled={pendingItems.length === 0}
              />
              <span>Queue ({loading ? "…" : (totalItems ?? items.length)})</span>
            </label>
            <span className="text-[11px] font-normal lowercase">{pendingItems.length} pending loaded</span>
          </div>
          {loading && (
            <div className="p-4 space-y-3 animate-pulse">
              {[...Array(4)].map((_, i) => (
                <div key={i} className="space-y-1.5">
                  <div className="h-4 w-3/4 rounded bg-slate-200/80" />
                  <div className="h-3 w-1/2 rounded bg-slate-200/50" />
                </div>
              ))}
            </div>
          )}
          {!loading && items.length === 0 && (
            <div className="px-4 py-6 text-xs text-slate-500 text-center">No approvals in queue.</div>
          )}
          {items.map((a) => (
            <div
              key={a.id}
              className={`w-full px-4 py-3 flex items-start gap-2.5 hover:bg-slate-50 transition-colors ${
                selected?.id === a.id ? "bg-brand-50/70" : ""
              }`}
            >
              {a.status === "pending" && (
                <input
                  type="checkbox"
                  aria-label={`Select ${a.business_name}`}
                  className="mt-1 shrink-0 h-4 w-4"
                  checked={selectedIds.includes(a.id)}
                  onChange={() => toggleCheck(a.id)}
                />
              )}
              <button
                type="button"
                onClick={() => pick(a)}
                className="flex-1 min-w-0 text-left focus:outline-none focus:ring-2 focus:ring-primary/40 rounded"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-slate-900 truncate">{a.business_name}</span>
                  <div className="flex items-center gap-1 shrink-0">
                    {a.channel === "whatsapp" && (
                      <span className="rounded bg-emerald-50 text-emerald-700 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-semibold">
                        WA
                      </span>
                    )}
                    <StatusBadge value={a.status} />
                  </div>
                </div>
                <div className="text-xs text-slate-500 truncate mt-0.5">
                  {a.channel === "whatsapp" ? `WhatsApp · ${a.phone || a.recipient_email.replace(/^whatsapp:/i, "")}` : a.recipient_email}
                  {a.has_website === false && " · No website"}
                </div>
                {a.report_opened && (
                  <div className="mt-1 flex items-center gap-1">
                    <span
                      title={a.report_viewed_at ? `Audit opened ${a.report_view_count || 1}x · last ${new Date(a.report_viewed_at).toLocaleString()}` : "Audit report opened"}
                      className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium border ${
                        a.viewed_no_reply
                          ? "bg-amber-50 text-amber-700 border-amber-200"
                          : "bg-emerald-50 text-emerald-700 border-emerald-200"
                      }`}
                    >
                      {a.viewed_no_reply ? <Eye className="h-2.5 w-2.5" aria-hidden="true" /> : <CheckCheck className="h-2.5 w-2.5" aria-hidden="true" />}
                      {a.viewed_no_reply ? `Read (${a.report_view_count || 1}x) · No reply` : `Read (${a.report_view_count || 1}x) · Replied`}
                    </span>
                  </div>
                )}
              </button>
            </div>
          ))}
          <InfiniteScrollSentinel
            loaded={items.length}
            total={totalItems}
            hasMore={Boolean(hasNextPage)}
            isLoading={loading}
            isFetchingMore={isFetchingNextPage}
            onLoadMore={() => fetchNextPage()}
            rootRef={queueScrollRef}
            itemLabel="drafts"
          />
        </div>

        <div className="card p-5 lg:col-span-2">
          {!selected ? (
            <p className="text-sm text-slate-500">Select an approval item to review.</p>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-2 pb-3 border-b border-slate-100">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">{selected.business_name}</h2>
                  <p className="text-xs text-slate-500">
                    {formatLabel(selected.specialty)} · {selected.city} ·{" "}
                    {isWhatsAppChannel ? `WhatsApp: ${selected.phone || selected.recipient_email.replace(/^whatsapp:/i, "")}` : `To: ${selected.recipient_email}`}
                    {selected.has_website === false && " · No Website (High Opportunity)"}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {whatsappUrl && (
                    <a
                      href={whatsappUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={isWhatsAppChannel ? "btn-primary text-xs py-1.5 px-3" : "btn-secondary text-xs py-1 px-2.5 text-emerald-600 border-emerald-500/30"}
                      title="Open manual pre-filled WhatsApp message"
                    >
                      <MessageCircle className="h-3.5 w-3.5" /> {isWhatsAppChannel ? "Open in WhatsApp" : "WhatsApp"}
                    </a>
                  )}
                  <StatusBadge value={selected.status} />
                </div>
              </div>

              {/* Pinned Audit Snapshot */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
                <div className="flex flex-wrap items-center gap-3">
                  <span>Audit: <strong className="tabular-nums text-slate-900">{selected.audit_score ?? "—"}</strong></span>
                  <span>LH Perf: <strong className="tabular-nums text-slate-900">{selected.lighthouse_perf ?? "—"}</strong></span>
                  <span>Mobile LCP: <strong className="tabular-nums text-slate-900">{selected.lcp_ms != null ? `${(selected.lcp_ms / 1000).toFixed(2)}s` : "—"}</strong></span>
                  {selected.is_placeholder && (
                    <span className="rounded bg-rose-500/15 border border-rose-500/30 text-rose-600 px-1.5 py-0.5 font-semibold text-[11px]">
                      Placeholder Site
                    </span>
                  )}
                  {selected.matched_offering && (
                    <span className="rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 px-2 py-0.5 font-semibold text-[11px]">
                      Pitch: {selected.matched_offering}
                    </span>
                  )}
                  {selected.report_opened && (
                    <span
                      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-semibold text-[11px] ${
                        selected.viewed_no_reply
                          ? "bg-amber-50 text-amber-700 border-amber-200"
                          : "bg-emerald-50 text-emerald-700 border-emerald-200"
                      }`}
                    >
                      <Eye className="h-3 w-3" aria-hidden="true" />
                      {selected.viewed_no_reply
                        ? `Report opened ${selected.report_view_count || 1}x · No reply yet`
                        : `Report opened ${selected.report_view_count || 1}x · Replied`}
                    </span>
                  )}
                </div>
                {selected.latest_audit_id && (
                  <Link href={`/audits/${selected.latest_audit_id}`} className="text-brand-700 font-medium hover:underline inline-flex items-center gap-1">
                    Full Audit <ExternalLink className="h-3 w-3" />
                  </Link>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div className="rounded bg-slate-50 border border-slate-200 p-3">
                  <div className="font-semibold text-slate-700 mb-1.5">Evidence References</div>
                  {(selected.evidence_summary || []).length > 0 ? (
                    <ul className="space-y-1 text-slate-600 list-disc list-inside">
                      {(selected.evidence_summary || []).map((ev: any, i: number) => (
                        <li key={i}>{ev.finding}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-slate-500 italic">No website audit evidence linked.</p>
                  )}
                </div>
                <div className="rounded bg-slate-50 border border-slate-200 p-3">
                  <div className="font-semibold text-slate-700 mb-1.5">Policy & Compliance Checks</div>
                  <div className="space-y-1">
                    {Object.entries(selected.compliance_checks || {}).map(([k, v]: [string, any]) => (
                      <div key={k} className="flex justify-between">
                        <span className="text-slate-600">{formatLabel(k)}</span>
                        <span className={v ? "text-emerald-700 font-medium" : "text-red-700 font-medium"}>{v ? "Pass" : "Fail"}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {selected.status === "pending" && (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={handleRedraft}
                    disabled={!!busyAction}
                    className="btn-secondary text-xs py-1.5 px-3 min-h-[36px]"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
                    {busyAction === "redraft" ? "Re-drafting with Agent…" : "Re-draft with AI Agent"}
                  </button>
                  <div className="flex items-center gap-2">
                    <label htmlFor="appr-template" className="label mb-0 sr-only">Apply Industry Template</label>
                    <CustomSelect
                      id="appr-template"
                      compact
                      ariaLabel="Apply industry template"
                      className="w-full sm:w-64"
                      value={templateId}
                      onChange={handleApplyTemplate}
                      placeholder="Template preset…"
                      options={EMAIL_TEMPLATE_PRESETS.map((t) => ({
                        value: t.id,
                        label: t.label,
                        sublabel: t.industry,
                      }))}
                    />
                  </div>
                </div>
              )}

              <div>
                <label htmlFor="appr-subject" className="label">Subject</label>
                <input id="appr-subject" className="input" value={subject} disabled={selected.status !== "pending"} onChange={(e) => setSubject(e.target.value)} />
              </div>
              <div>
                <label htmlFor="appr-body" className="label">Message Body</label>
                <textarea id="appr-body" ref={bodyRef} className="input min-h-[190px] font-sans" value={body} disabled={selected.status !== "pending"} onChange={(e) => setBody(e.target.value)} />
              </div>
              <div className="text-[11px] font-mono text-slate-500 truncate">
                SHA-256 Content Hash: {selected.content_hash}
              </div>

              {selected.status === "pending" ? (
                <div className="space-y-3 pt-2 border-t border-slate-100">
                  <label htmlFor="appr-note" className="sr-only">Reviewer note</label>
                  <input id="appr-note" className="input" placeholder="Optional reviewer note..." value={note} onChange={(e) => setNote(e.target.value)} />
                  <div className="flex flex-wrap gap-2">
                    <button onClick={handleApprove} disabled={!!busyAction} className="btn-primary min-h-[40px]">
                      <Check className="h-4 w-4" aria-hidden="true" /> {busyAction === "approve" ? "Approving…" : "Approve Version (Alt+A)"}
                    </button>
                    <button onClick={() => setConfirmReject("single")} disabled={!!busyAction} className="btn-secondary min-h-[40px] text-rose-700 border-rose-200 hover:bg-rose-50">
                      <X className="h-4 w-4" aria-hidden="true" /> {busyAction === "reject" ? "Rejecting…" : "Reject (Alt+R)"}
                    </button>
                  </div>
                </div>
              ) : (
                selected.message_id && (
                  <div className="pt-2 border-t border-slate-100">
                    {isDispatched ? (
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                        <Check className="h-4 w-4" aria-hidden="true" /> Dispatched safely
                      </span>
                    ) : (
                      <button onClick={handleSend} disabled={!!busyAction} className="btn-primary min-h-[40px]">
                        <Send className="h-4 w-4" aria-hidden="true" /> {busyAction === "send" ? "Sending…" : "Dispatch Approved Message"}
                      </button>
                    )}
                  </div>
                )
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
