"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Send, X } from "lucide-react";
import { apiFetch, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function ApprovalsPage() {
  const queryClient = useQueryClient();
  const { data: items = [], isLoading: loading } = useQuery({
    queryKey: ["approvals"],
    queryFn: () => apiFetch<any[]>("/approvals"),
  });
  const [selected, setSelected] = useState<any | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState("");
  const [busyAction, setBusyAction] = useState<"" | "approve" | "reject" | "send">("");
  const [dispatchedIds, setDispatchedIds] = useState<string[]>([]);

  const load = async () => {
    await queryClient.invalidateQueries({ queryKey: ["approvals"] });
    await queryClient.invalidateQueries({ queryKey: ["overview"] });
  };

  const pick = (item: any) => {
    setSelected(item);
    setSubject(item.subject);
    setBody(item.body);
    setNote("");
  };

  useEffect(() => {
    if (items.length > 0 && !selected) {
      pick(items[0]);
    }
  }, [items, selected]);

  const handleApprove = async () => {
    if (!selected || busyAction) return;
    setMsg("");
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
      setMsg(`Approved (immutable hash ${res.content_hash.slice(0, 12)}). Ready for safe dispatch.`);
      await load();
      setSelected(res);
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusyAction("");
    }
  };

  const handleReject = async () => {
    if (!selected || busyAction) return;
    setMsg("");
    setBusyAction("reject");
    try {
      await apiFetch(`/approvals/${selected.id}/reject`, {
        method: "POST",
        body: JSON.stringify({ note: note || "Rejected in human review" }),
      });
      setMsg("Message rejected and recorded in immutable approval log.");
      await load();
    } catch (e: any) {
      setMsg(e.message);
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
      setMsg(`Dispatched via safe adapter (${res.provider_message_id}).`);
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusyAction("");
    }
  };

  return (
    <div>
      <PageHeader
        title="Approval Center"
        description="100% of initial outreach requires human approval bound to an immutable SHA-256 content hash."
      />

      {msg && <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{msg}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="card divide-y divide-slate-100 h-fit">
          <div className="px-4 py-3 text-xs font-semibold uppercase text-slate-500">
            Queue ({loading ? "…" : items.length})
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
            <button
              key={a.id}
              onClick={() => pick(a)}
              className={`w-full text-left px-4 py-3 hover:bg-slate-50 transition-colors ${
                selected?.id === a.id ? "bg-brand-50/70" : ""
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium text-slate-900 truncate">{a.business_name}</span>
                <StatusBadge value={a.status} />
              </div>
              <div className="text-xs text-slate-500 truncate mt-0.5">{a.recipient_email}</div>
            </button>
          ))}
        </div>

        <div className="card p-5 lg:col-span-2">
          {!selected ? (
            <p className="text-sm text-slate-500">Select an approval item to review.</p>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-2 pb-3 border-b border-slate-100">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">{selected.business_name}</h2>
                  <p className="text-xs text-slate-500">{formatLabel(selected.specialty)} · {selected.city} · To: {selected.recipient_email}</p>
                </div>
                <StatusBadge value={selected.status} />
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
                    <p className="text-slate-500 italic">No website audit evidence linked (prospect has no audited site yet).</p>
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

              <div>
                <label className="label">Subject</label>
                <input className="input" value={subject} disabled={selected.status !== "pending"} onChange={(e) => setSubject(e.target.value)} />
              </div>
              <div>
                <label className="label">Message Body</label>
                <textarea className="input min-h-[190px] font-sans" value={body} disabled={selected.status !== "pending"} onChange={(e) => setBody(e.target.value)} />
              </div>
              <div className="text-[11px] font-mono text-slate-500 truncate">
                SHA-256 Content Hash: {selected.content_hash}
              </div>

              {selected.status === "pending" ? (
                <div className="space-y-3 pt-2 border-t border-slate-100">
                  <input className="input" placeholder="Optional reviewer note..." value={note} onChange={(e) => setNote(e.target.value)} />
                  <div className="flex gap-2">
                    <button onClick={handleApprove} disabled={!!busyAction} className="btn-primary">
                      <Check className="h-4 w-4" /> {busyAction === "approve" ? "Approving…" : "Approve Version"}
                    </button>
                    <button onClick={handleReject} disabled={!!busyAction} className="btn-secondary text-red-700 border-red-200 hover:bg-red-50">
                      <X className="h-4 w-4" /> {busyAction === "reject" ? "Rejecting…" : "Reject"}
                    </button>
                  </div>
                </div>
              ) : (
                selected.message_id && (
                  <div className="pt-2 border-t border-slate-100">
                    {dispatchedIds.includes(selected.message_id) ? (
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                        <Check className="h-4 w-4" /> Dispatched safely
                      </span>
                    ) : (
                      <button onClick={handleSend} disabled={!!busyAction} className="btn-primary">
                        <Send className="h-4 w-4" /> {busyAction === "send" ? "Sending…" : "Dispatch Approved Message"}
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
