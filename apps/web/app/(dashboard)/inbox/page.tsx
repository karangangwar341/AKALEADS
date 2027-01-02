"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCheck, Eye } from "lucide-react";
import { apiFetch, apiFetchWithMeta, formatLabel, type PaginationMeta } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { Banner, ErrorState, type BannerMessage } from "@/components/ui/feedback";
import { TimeRangeFilter } from "@/components/ui/time-range-filter";
import { InfiniteScrollSentinel } from "@/components/ui/infinite-scroll-sentinel";

const SHOW_SIMULATOR = process.env.NODE_ENV !== "production";
const CONV_PAGE_SIZE = 20;

export default function InboxPage() {
  const [conversations, setConversations] = useState<any[]>([]);
  const [convMeta, setConvMeta] = useState<PaginationMeta>({});
  const [loadingList, setLoadingList] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [days, setDays] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [active, setActive] = useState<any | null>(null);
  const [simBody, setSimBody] = useState("");
  const [replyBody, setReplyBody] = useState("");
  const [notice, setNotice] = useState<BannerMessage | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [qual, setQual] = useState<any | null>(null);
  const [qualBusy, setQualBusy] = useState(false);
  const convScrollRef = useRef<HTMLDivElement>(null);
  const listReqIdRef = useRef(0);
  const convLenRef = useRef(0);
  convLenRef.current = conversations.length;
  const activeIdRef = useRef<string | null>(null);
  activeIdRef.current = active?.id || null;

  const openConv = useCallback(async (id: string) => {
    try {
      const detail = await apiFetch<any>(`/conversations/${id}`);
      setActive(detail);
      setQual(null);
      // Always reset draft to match the newly selected conversation so text never bleeds across threads
      setReplyBody(detail?.suggested_reply || "");
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message || "Failed to open conversation." });
    }
  }, []);

  const loadList = useCallback(async (reset = true) => {
    const reqId = ++listReqIdRef.current;
    setLoadErr("");
    if (reset) setLoadingList(true);
    else setLoadingMore(true);
    try {
      const offset = reset ? 0 : convLenRef.current;
      const qs = new URLSearchParams();
      qs.set("limit", String(CONV_PAGE_SIZE));
      qs.set("offset", String(offset));
      if (days) qs.set("days", days);
      if (statusFilter) qs.set("status", statusFilter);
      const res = await apiFetchWithMeta<any[]>(`/conversations?${qs.toString()}`);
      if (reqId !== listReqIdRef.current) return;
      const rows = res.data || [];
      setConvMeta(res.meta || {});
      if (reset) {
        setConversations(rows);
        if (rows.length > 0) {
          const currentActiveId = activeIdRef.current;
          if (!currentActiveId || !rows.some((r) => r.id === currentActiveId)) {
            void openConv(rows[0].id);
          }
        } else {
          setActive(null);
        }
      } else {
        setConversations((prev) => {
          const seen = new Set(prev.map((x) => x.id));
          return [...prev, ...rows.filter((x) => !seen.has(x.id))];
        });
      }
    } catch (err: any) {
      if (reqId !== listReqIdRef.current) return;
      setLoadErr(err.message || "Failed to load conversations.");
    } finally {
      if (reqId === listReqIdRef.current) {
        setLoadingList(false);
        setLoadingMore(false);
      }
    }
  }, [days, statusFilter, openConv]);

  const handleQualify = async () => {
    if (!active) return;
    setQualBusy(true);
    setNotice(null);
    try {
      const res = await apiFetch<any>(`/conversations/${active.id}/qualify`, { method: "POST" });
      setQual(res);
      setNotice({ tone: "success", text: `Sales Qualifier scored ${res.qualification.qualification_score}/100 (${res.model}).` });
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message });
    } finally {
      setQualBusy(false);
    }
  };

  useEffect(() => { loadList(true); }, [loadList]);

  const handleSendReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!active || !replyBody.trim()) return;
    setNotice(null);
    try {
      const res = await apiFetch<any>(`/conversations/${active.id}/reply`, {
        method: "POST",
        body: JSON.stringify({ body: replyBody }),
      });
      setReplyBody("");
      setNotice({ tone: "success", text: `Reply dispatched via safe adapter (${res.provider_message_id}).` });
      await openConv(active.id);
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message });
    }
  };

  const handleSimulateReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!active || !simBody.trim()) return;
    setNotice(null);
    try {
      const res = await apiFetch<any>(`/conversations/${active.id}/simulate-reply`, {
        method: "POST",
        body: JSON.stringify({ body: simBody }),
      });
      setSimBody("");
      setNotice({
        tone: "info",
        text: `Classified as "${res.classification.category}" (${Math.round(res.classification.confidence * 100)}%)${res.suppressed ? " — contact suppressed immediately." : ""}`,
      });
      await openConv(active.id);
      await loadList(true);
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message || "Failed to simulate reply." });
    }
  };

  if (loadErr) {
    return (
      <div>
        <PageHeader title="Communication Hub" description="Three-column inbox with deterministic opt-out enforcement." />
        <ErrorState message={loadErr} onRetry={() => loadList(true)} />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Communication Hub"
        description="Three-column inbox with deterministic opt-out enforcement and AI reply classification."
      />

      <Banner message={notice} onDismiss={() => setNotice(null)} className="mb-4" />

      <div className="card p-3 mb-4 flex flex-wrap items-center gap-2">
        <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
          {[
            { value: "", label: "All" },
            { value: "open", label: "Open" },
            { value: "closed", label: "Closed" },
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
        <TimeRangeFilter value={days} onChange={setDays} ariaLabel="Filter conversations by time range" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Column 1: Conversations */}
        <div ref={convScrollRef} className="card lg:col-span-3 divide-y divide-slate-100 h-fit max-h-[70vh] overflow-y-auto">
          <div className="sticky top-0 z-10 bg-white px-4 py-3 text-xs font-semibold uppercase text-slate-500">
            Conversations ({loadingList ? "…" : (convMeta.total ?? conversations.length)})
          </div>
          {loadingList && conversations.length === 0 && (
            <div className="p-4 text-xs text-slate-500">Loading conversations…</div>
          )}
          {conversations.map((c) => (
            <button
              key={c.id}
              onClick={() => openConv(c.id)}
              className={`w-full text-left px-4 py-3 hover:bg-slate-50 ${active?.id === c.id ? "bg-brand-50/70" : ""}`}
            >
              <div className="text-sm font-medium text-slate-900 truncate">{c.business_name}</div>
              <div className="text-xs text-slate-500 truncate mt-0.5">{c.subject}</div>
              <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                {c.report_opened && (
                  <span
                    title={c.report_viewed_at ? `Audit opened ${c.report_view_count || 1}x · last ${new Date(c.report_viewed_at).toLocaleString()}` : "Audit report opened"}
                    className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium border ${
                      c.viewed_no_reply
                        ? "bg-amber-50 text-amber-700 border-amber-200"
                        : "bg-emerald-50 text-emerald-700 border-emerald-200"
                    }`}
                  >
                    {c.viewed_no_reply ? <Eye className="h-2.5 w-2.5" aria-hidden="true" /> : <CheckCheck className="h-2.5 w-2.5" aria-hidden="true" />}
                    {c.viewed_no_reply ? "Opened · No reply" : "Read · Replied"}
                  </span>
                )}
                {c.last_reply_category && <StatusBadge value={c.last_reply_category} />}
                {c.suppressed && <StatusBadge value="suppressed" />}
              </div>
            </button>
          ))}
          {!loadingList && conversations.length === 0 && <div className="p-4 text-xs text-slate-500">No conversations match the current filters.</div>}
          <InfiniteScrollSentinel
            loaded={conversations.length}
            total={convMeta.total}
            hasMore={Boolean(convMeta.has_more)}
            isLoading={loadingList}
            isFetchingMore={loadingMore}
            onLoadMore={() => loadList(false)}
            rootRef={convScrollRef}
            itemLabel="threads"
          />
        </div>

        {/* Column 2: Message Thread */}
        <div className="card lg:col-span-6 p-4 flex flex-col gap-3">
          {!active ? (
            <p className="text-sm text-slate-500">Select a conversation to view messages.</p>
          ) : (
            <>
              <div className="border-b border-slate-100 pb-3">
                <h2 className="text-base font-semibold text-slate-900">{active.subject}</h2>
                <p className="text-xs text-slate-500">{active.business_name} · {active.lead_email}</p>
              </div>
              <div className="space-y-3 max-h-[380px] overflow-y-auto pr-1">
                {(active.messages || []).map((m: any) => (
                  <div
                    key={m.id}
                    className={`rounded-lg border p-3 text-sm ${
                      m.direction === "inbound"
                        ? "bg-white border-slate-200 mr-6"
                        : "bg-brand-50/50 border-teal-100 ml-6"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[11px] text-slate-500 mb-1">
                      <span className="font-medium uppercase">{m.direction} · {m.sender}</span>
                      <div className="flex items-center gap-1.5">
                        {m.direction === "outbound" && m.report_opened && (
                          <span
                            title={m.report_opened_at ? `Audit report opened ${new Date(m.report_opened_at).toLocaleString()}` : "Audit report opened"}
                            className="inline-flex items-center gap-0.5 text-[10px] font-medium text-emerald-700"
                          >
                            <CheckCheck className="h-3 w-3" aria-hidden="true" /> Read
                          </span>
                        )}
                        <StatusBadge value={m.classification || m.status} />
                      </div>
                    </div>
                    <p className="text-slate-800 whitespace-pre-wrap">{m.body}</p>
                  </div>
                ))}
              </div>
              <form onSubmit={handleSendReply} className="pt-3 border-t border-slate-100 space-y-2">
                <label htmlFor="inbox-reply" className="label">Send human-reviewed reply</label>
                <textarea
                  id="inbox-reply"
                  className="input min-h-[80px]"
                  placeholder={active.suppressed ? "Contact is suppressed — replies blocked." : "Write or edit your reply..."}
                  value={replyBody}
                  disabled={active.suppressed}
                  onChange={(e) => setReplyBody(e.target.value)}
                />
                <button type="submit" disabled={active.suppressed || !replyBody.trim()} className="btn-primary text-xs min-h-[38px]">
                  Send Reply
                </button>
              </form>
              {SHOW_SIMULATOR && (
                <form onSubmit={handleSimulateReply} className="pt-3 border-t border-slate-100 space-y-2">
                  <label htmlFor="inbox-sim" className="label">Simulate inbound reply (dev only)</label>
                  <textarea
                    id="inbox-sim"
                    className="input min-h-[70px]"
                    placeholder="Try: 'How much does a website cost?' or 'Please unsubscribe me'"
                    value={simBody}
                    onChange={(e) => setSimBody(e.target.value)}
                  />
                  <button type="submit" className="btn-secondary text-xs min-h-[38px]">Ingest & Classify Reply</button>
                </form>
              )}
            </>
          )}
        </div>

        {/* Column 3: Prospect Context */}
        <div className="card lg:col-span-3 p-4 space-y-3 h-fit">
          <h2 className="text-xs font-semibold uppercase text-slate-500">Prospect & Classification</h2>
          {active ? (
            <>
              <div className="text-sm space-y-1.5">
                <div className="font-semibold text-slate-900">{active.business_name}</div>
                <div className="text-xs text-slate-600">{formatLabel(active.specialty)} · {active.city}</div>
                <div className="flex items-center gap-2 pt-1">
                  <span className="text-xs text-slate-500">Outreach:</span>
                  <span className={`text-xs font-medium ${active.suppressed ? "text-red-700" : "text-emerald-700"}`}>
                    {active.suppressed ? "Suppressed (opted out)" : "Allowed (not opted out)"}
                  </span>
                </div>
              </div>
              {active.report_opened && (
                <div
                  className={`rounded border p-3 text-xs space-y-1 ${
                    active.viewed_no_reply
                      ? "bg-amber-50/70 border-amber-200 text-amber-900"
                      : "bg-emerald-50/70 border-emerald-200 text-emerald-900"
                  }`}
                >
                  <div className="flex items-center gap-1.5 font-semibold">
                    {active.viewed_no_reply ? <Eye className="h-3.5 w-3.5" aria-hidden="true" /> : <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />}
                    <span>Audit Report Read Receipt</span>
                  </div>
                  <div>Opened <strong className="tabular-nums">{active.report_view_count || 1}x</strong></div>
                  {active.report_viewed_at && (
                    <div className="opacity-80">Last viewed: {new Date(active.report_viewed_at).toLocaleString()}</div>
                  )}
                  <div className="font-medium pt-0.5">
                    {active.viewed_no_reply ? "No reply yet (viewed & ignored)" : "Prospect replied"}
                  </div>
                </div>
              )}
              {active.last_reply_category && (
                <div className="rounded bg-slate-50 border border-slate-200 p-3 text-xs space-y-1">
                  <div className="text-slate-500">AI Classification</div>
                  <div className="flex items-center justify-between">
                    <StatusBadge value={active.last_reply_category} />
                    <span className="font-medium text-slate-700">{Math.round((active.last_reply_confidence || 0) * 100)}%</span>
                  </div>
                </div>
              )}
              {active.suggested_reply && (
                <div className="rounded bg-brand-50/50 border border-teal-200 p-3 text-xs space-y-1">
                  <div className="font-semibold text-brand-800">Suggested Draft Reply</div>
                  <p className="text-slate-700">{active.suggested_reply}</p>
                </div>
              )}
              <button
                type="button"
                onClick={handleQualify}
                disabled={qualBusy}
                className="btn-secondary w-full text-xs py-1.5"
              >
                {qualBusy ? "Qualifying..." : "Qualify with AI (Sales Qualifier)"}
              </button>
              {qual?.qualification && (
                <div className="rounded bg-slate-50 border border-slate-200 p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between font-semibold text-slate-800">
                    <span>Qualification Score</span>
                    <span className="tabular-nums">{qual.qualification.qualification_score}/100</span>
                  </div>
                  <div className="text-slate-600">Urgency: {formatLabel(qual.qualification.urgency)} · DM: {formatLabel(qual.qualification.decision_maker_status)}</div>
                  <div className="text-slate-600">Budget: {qual.qualification.budget_signal}</div>
                  <div className="text-slate-600">Meeting ready: {qual.qualification.ready_for_meeting ? "Yes" : "Not yet"}</div>
                  <div className="text-slate-600">Opportunity signal: {qual.qualification.create_opportunity ? "Yes" : "Needs more info"}</div>
                  <p className="text-slate-500 pt-1">{qual.qualification.reasoning}</p>
                </div>
              )}
            </>
          ) : (
            <p className="text-xs text-slate-500">No thread selected.</p>
          )}
        </div>
      </div>
    </div>
  );
}
