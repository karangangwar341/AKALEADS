"use client";

import { useEffect, useState } from "react";
import { apiFetch, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function InboxPage() {
  const [conversations, setConversations] = useState<any[]>([]);
  const [active, setActive] = useState<any | null>(null);
  const [simBody, setSimBody] = useState("");
  const [replyBody, setReplyBody] = useState("");
  const [notice, setNotice] = useState("");
  const [qual, setQual] = useState<any | null>(null);
  const [qualBusy, setQualBusy] = useState(false);

  const loadList = async () => {
    const list = await apiFetch<any[]>("/conversations");
    setConversations(list);
    if (list.length > 0 && !active) {
      await openConv(list[0].id);
    }
  };

  const openConv = async (id: string) => {
    const detail = await apiFetch<any>(`/conversations/${id}`);
    setActive(detail);
    setQual(null);
    if (detail?.suggested_reply && !replyBody) {
      setReplyBody(detail.suggested_reply);
    }
  };

  const handleQualify = async () => {
    if (!active) return;
    setQualBusy(true);
    setNotice("");
    try {
      const res = await apiFetch<any>(`/conversations/${active.id}/qualify`, { method: "POST" });
      setQual(res);
      setNotice(`Sales Qualifier scored ${res.qualification.qualification_score}/100 (${res.model}).`);
    } catch (err: any) {
      setNotice(err.message);
    } finally {
      setQualBusy(false);
    }
  };

  useEffect(() => { loadList().catch(() => {}); }, []);

  const handleSendReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!active || !replyBody.trim()) return;
    setNotice("");
    try {
      const res = await apiFetch<any>(`/conversations/${active.id}/reply`, {
        method: "POST",
        body: JSON.stringify({ body: replyBody }),
      });
      setReplyBody("");
      setNotice(`Reply dispatched via safe adapter (${res.provider_message_id}).`);
      await openConv(active.id);
    } catch (err: any) {
      setNotice(err.message);
    }
  };

  const handleSimulateReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!active || !simBody.trim()) return;
    setNotice("");
    const res = await apiFetch<any>(`/conversations/${active.id}/simulate-reply`, {
      method: "POST",
      body: JSON.stringify({ body: simBody }),
    });
    setSimBody("");
    setNotice(`Classified as "${res.classification.category}" (${Math.round(res.classification.confidence * 100)}%)${res.suppressed ? " — contact suppressed immediately." : ""}`);
    await openConv(active.id);
    await loadList();
  };

  return (
    <div>
      <PageHeader
        title="Communication Hub"
        description="Three-column inbox with deterministic opt-out enforcement and AI reply classification."
      />

      {notice && <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{notice}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Column 1: Conversations */}
        <div className="card lg:col-span-3 divide-y divide-slate-100 h-fit">
          <div className="px-4 py-3 text-xs font-semibold uppercase text-slate-500">Conversations ({conversations.length})</div>
          {conversations.map((c) => (
            <button
              key={c.id}
              onClick={() => openConv(c.id)}
              className={`w-full text-left px-4 py-3 hover:bg-slate-50 ${active?.id === c.id ? "bg-brand-50/70" : ""}`}
            >
              <div className="text-sm font-medium text-slate-900 truncate">{c.business_name}</div>
              <div className="text-xs text-slate-500 truncate mt-0.5">{c.subject}</div>
              <div className="flex items-center gap-1.5 mt-1.5">
                {c.last_reply_category && <StatusBadge value={c.last_reply_category} />}
                {c.suppressed && <StatusBadge value="suppressed" />}
              </div>
            </button>
          ))}
          {conversations.length === 0 && <div className="p-4 text-xs text-slate-500">No conversations yet.</div>}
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
                      <StatusBadge value={m.classification || m.status} />
                    </div>
                    <p className="text-slate-800 whitespace-pre-wrap">{m.body}</p>
                  </div>
                ))}
              </div>
              <form onSubmit={handleSendReply} className="pt-3 border-t border-slate-100 space-y-2">
                <label className="label">Send human-reviewed reply</label>
                <textarea
                  className="input min-h-[80px]"
                  placeholder={active.suppressed ? "Contact is suppressed — replies blocked." : "Write or edit your reply..."}
                  value={replyBody}
                  disabled={active.suppressed}
                  onChange={(e) => setReplyBody(e.target.value)}
                />
                <button type="submit" disabled={active.suppressed || !replyBody.trim()} className="btn-primary text-xs">
                  Send Reply
                </button>
              </form>
              <form onSubmit={handleSimulateReply} className="pt-3 border-t border-slate-100 space-y-2">
                <label className="label">Simulate inbound reply (tests Reply Intelligence & opt-out policy)</label>
                <textarea
                  className="input min-h-[70px]"
                  placeholder="Try: 'How much does a clinic website cost?' or 'Please unsubscribe me'"
                  value={simBody}
                  onChange={(e) => setSimBody(e.target.value)}
                />
                <button type="submit" className="btn-primary text-xs">Ingest & Classify Reply</button>
              </form>
            </>
          )}
        </div>

        {/* Column 3: Prospect Context */}
        <div className="card lg:col-span-3 p-4 space-y-3 h-fit">
          <h3 className="text-xs font-semibold uppercase text-slate-500">Prospect & Classification</h3>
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
