"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, Download, Eye, Share2 } from "lucide-react";
import { API_BASE, apiFetch, formatLabel, getToken } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";
import { Banner, ErrorState, type BannerMessage } from "@/components/ui/feedback";

export default function AuditDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [audit, setAudit] = useState<any>(null);
  const [loadErr, setLoadErr] = useState("");
  const [exporting, setExporting] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [exportMsg, setExportMsg] = useState<BannerMessage | null>(null);

  const copyShareLink = async () => {
    setSharing(true);
    setExportMsg(null);
    try {
      const res = await apiFetch<any>(`/audits/${id}/share-link`, { method: "POST" });
      const fullUrl = `${window.location.origin}${res.share_path}`;
      let copied = false;
      if (navigator.clipboard?.writeText) {
        try {
          await navigator.clipboard.writeText(fullUrl);
          copied = true;
        } catch {
          copied = false;
        }
      }
      const exp = new Date(res.expires_at).toLocaleDateString();
      setExportMsg({
        tone: copied ? "success" : "info",
        text: copied
          ? `Shareable link copied (expires ${exp}): ${fullUrl}`
          : `Shareable link created (copy manually, expires ${exp}): ${fullUrl}`,
      });
    } catch (err: any) {
      setExportMsg({ tone: "error", text: err?.message || "Could not create share link." });
    } finally {
      setSharing(false);
    }
  };

  const loadAudit = () => {
    setLoadErr("");
    apiFetch(`/audits/${id}`)
      .then(setAudit)
      .catch((err) => setLoadErr(err.message || "Failed to load audit report."));
  };

  useEffect(() => {
    loadAudit();
  }, [id]);

  const exportReport = async () => {
    setExporting(true);
    setExportMsg(null);
    try {
      const token = getToken();
      const resp = await fetch(`${API_BASE}/audits/${id}/report`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "include",
      });
      if (!resp.ok) {
        throw new Error(`Export failed (${resp.status}). Please refresh or sign in again.`);
      }
      const html = await resp.text();
      const blob = new Blob([html], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const safeName = String(audit?.business_name || "website-audit")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "") || "website-audit";
      const a = document.createElement("a");
      a.href = url;
      a.download = `${safeName}-audit-report.html`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExportMsg({ tone: "success", text: "HTML report downloaded." });
    } catch (err: any) {
      setExportMsg({ tone: "error", text: err?.message || "Could not export HTML report." });
    } finally {
      setExporting(false);
    }
  };

  if (loadErr) {
    return (
      <div>
        <Link href="/audits" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800 mb-2">
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> Back to Website Audits
        </Link>
        <ErrorState message={loadErr} onRetry={loadAudit} />
      </div>
    );
  }
  if (!audit) return <div className="text-sm text-slate-500">Loading audit report...</div>;
  const psi = audit.page_metadata?.pagespeed || {};
  const campaignChecks: any[] = Array.isArray(audit.page_metadata?.campaign_checks) ? audit.page_metadata.campaign_checks : [];
  const foundChecks = campaignChecks.filter((c) => c.status === "found").length;
  const op: any = audit.page_metadata?.online_presence || null;

  return (
    <div>
      <Link href="/audits" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800 mb-2">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to Website Audits
      </Link>
      <PageHeader
        title={`${audit.business_name} — Audit Report`}
        description={`${audit.target_url} · ${audit.pages_crawled || 1} page(s) crawled`}
        actions={
          <>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-600" title="Tracked views on shared audit link">
              <Eye className="h-3.5 w-3.5 text-emerald-500" /> {audit.view_count ?? 0} views
            </span>
            <button onClick={copyShareLink} disabled={sharing} className="btn-secondary">
              <Share2 className="h-4 w-4" /> {sharing ? "Creating…" : "Copy Share Link"}
            </button>
            <button onClick={exportReport} disabled={exporting} className="btn-secondary">
              <Download className="h-4 w-4" /> {exporting ? "Exporting…" : "Export HTML Report"}
            </button>
            <StatusBadge value={audit.status} />
          </>
        }
      />

      <Banner message={exportMsg} onDismiss={() => setExportMsg(null)} className="mb-4" />

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-3 mb-5">
        <div className="card p-4">
          <div className="text-xs text-slate-500">Overall Score</div>
          <div className="text-3xl font-semibold text-slate-900 mt-1 tabular-nums">{audit.overall_score ?? "—"}<span className="text-sm text-slate-400">/100</span></div>
        </div>
        <div className="card p-4">
          <div className="text-xs text-slate-500">HTTPS / SSL</div>
          <div className="text-lg font-semibold text-slate-900 mt-1">{audit.has_ssl ? "Enabled" : "Missing"}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs text-slate-500">HTTP Status</div>
          <div className="text-lg font-semibold text-slate-900 mt-1 tabular-nums">{audit.http_status ?? "—"}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs text-slate-500">Recommended Offering</div>
          <div className="text-sm font-medium text-brand-700 mt-1">{audit.recommended_service}</div>
        </div>
      </div>

      {(psi.lcp_ms != null || psi.performance_score != null) && (
        <div className="card p-4 mb-5">
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Core Web Vitals (Mobile Google Lighthouse)</h2>
          <div className="grid grid-cols-2 md:grid-cols-6 gap-3 text-sm">
            <div><div className="text-xs text-slate-500">Performance</div><div className="font-semibold tabular-nums">{psi.performance_score ?? "—"}</div></div>
            <div><div className="text-xs text-slate-500">Lighthouse SEO</div><div className="font-semibold tabular-nums">{psi.seo_score ?? "—"}</div></div>
            <div><div className="text-xs text-slate-500">Lighthouse A11y</div><div className="font-semibold tabular-nums">{psi.accessibility_score ?? "—"}</div></div>
            <div><div className="text-xs text-slate-500">LCP (ms)</div><div className="font-semibold tabular-nums">{psi.lcp_ms ?? "—"}</div></div>
            <div><div className="text-xs text-slate-500">CLS</div><div className="font-semibold tabular-nums">{psi.cls ?? "—"}</div></div>
            <div><div className="text-xs text-slate-500">INP (ms)</div><div className="font-semibold tabular-nums">{psi.inp_ms ?? "—"}</div></div>
          </div>
        </div>
      )}

      {campaignChecks.length > 0 && (
        <div className="card p-4 mb-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                Campaign &amp; Readiness Checklist
              </h2>
              {audit.page_metadata?.campaign_name && (
                <p className="text-xs text-slate-500 mt-0.5">{audit.page_metadata.campaign_name}</p>
              )}
            </div>
            <span className="text-xs font-medium px-2.5 py-1 rounded-full border border-slate-200 bg-slate-50 text-slate-700 tabular-nums">
              {foundChecks}/{campaignChecks.length} detected
            </span>
          </div>
          <div className="space-y-2">
            {campaignChecks.map((c: any) => {
              const found = c.status === "found";
              return (
                <div key={c.key || c.label} className="rounded-lg border border-slate-200 p-3 flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-0.5 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`text-[10px] font-semibold uppercase px-2 py-0.5 rounded-full border ${
                          found
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-rose-50 text-rose-700 border-rose-200"
                        }`}
                      >
                        {found ? "Found" : "Missing"}
                      </span>
                      <span className="text-sm font-medium text-slate-900">{c.label}</span>
                    </div>
                    <p className="text-xs text-slate-600">{c.evidence}</p>
                    {!found && c.recommendation && (
                      <p className="text-xs text-slate-500">{c.recommendation}</p>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          <p className="text-[11px] text-slate-500 mt-3">
            Automated checks measure observable website content only. Verify any official government circular or statutory rule before asserting legal requirements in outreach.
          </p>
        </div>
      )}

      {op && (
        <div className="card p-4 mb-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Online Presence &amp; Digital Footprint</h2>
              <p className="text-xs text-slate-500 mt-0.5">Search visibility, social profiles, directories, email/DNS trust &amp; Google reviews</p>
            </div>
            <span className="text-xs font-medium px-2.5 py-1 rounded-full border border-slate-200 bg-slate-50 text-slate-700 tabular-nums">
              {op.score ?? "—"}/100
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-slate-500 mb-1">Brand Search (own site)</div>
              <div className="font-semibold text-slate-900">
                {op.search_visibility?.official_site_rank
                  ? `#${op.search_visibility.official_site_rank} in top results`
                  : op.search_visibility?.status === "checked"
                  ? "Not in top 8 results"
                  : "Not checked"}
              </div>
              {op.search_visibility?.directory_outranks_site && (
                <div className="text-[11px] text-amber-700 mt-0.5">Directories outrank own website</div>
              )}
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-slate-500 mb-1">Social Profiles</div>
              {(op.social_profiles || []).length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {op.social_profiles.map((s: any) => (
                    <span key={s.platform} className="rounded bg-emerald-50 text-emerald-700 border border-emerald-200 px-1.5 py-0.5 font-medium">
                      {s.platform}
                    </span>
                  ))}
                </div>
              ) : (
                <div className="font-semibold text-rose-700">None detected</div>
              )}
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-slate-500 mb-1">Email &amp; Domain Trust</div>
              <div className="font-semibold text-slate-900">
                {op.email_domain_trust?.uses_free_webmail
                  ? "Free webmail (no custom domain)"
                  : op.email_domain_trust?.email_type === "custom_domain"
                  ? "Custom domain email"
                  : "No public email listed"}
              </div>
              {op.email_domain_trust?.dns_status === "checked" && (
                <div className="text-[11px] text-slate-600 mt-0.5">
                  MX {op.email_domain_trust.has_mx ? "✓" : "✗"} · SPF {op.email_domain_trust.has_spf ? "✓" : "✗"} · DMARC {op.email_domain_trust.has_dmarc ? "✓" : "✗"}
                </div>
              )}
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-slate-500 mb-1">Google Maps &amp; Reviews</div>
              {op.google_business?.status === "available" ? (
                <div className="font-semibold text-slate-900">
                  {op.google_business.rating ?? "—"}★ ({op.google_business.reviews_count ?? "—"} reviews)
                </div>
              ) : (
                <div className="text-slate-500">No Maps snapshot yet</div>
              )}
            </div>
          </div>
          <div className="mt-3 text-xs text-slate-600">
            <span className="font-medium text-slate-700">Directories detected:</span>{" "}
            {(op.directory_listings || []).length > 0
              ? op.directory_listings.map((d: any) => d.platform).join(", ")
              : "None in top brand search results"}
          </div>
        </div>
      )}

      <div className="card p-4 mb-5">
        <h2 className="text-sm font-semibold text-slate-900 mb-3">Category Scores</h2>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {Object.entries(audit.category_scores || {}).map(([k, v]: [string, any]) => (
            <div key={k}>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-slate-600">{formatLabel(k)}</span>
                <span className="font-medium tabular-nums">{v}</span>
              </div>
              <div className="h-2 bg-slate-100 rounded overflow-hidden">
                <div className="h-full bg-brand-700" style={{ width: `${Math.min(100, Number(v))}%` }} />
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-900">Evidence-Backed Findings ({(audit.findings || []).length})</h2>
        {(audit.findings || []).map((f: any) => (
          <div key={f.id} className="card p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
              <div className="flex items-center gap-2">
                <StatusBadge value={f.severity} />
                <span className="text-xs font-medium uppercase text-slate-500">{formatLabel(f.category)}</span>
                <span className="text-[11px] rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">{f.fact_type}</span>
              </div>
              <span className="text-xs text-slate-500">Confidence {Math.round((f.confidence || 0) * 100)}%</span>
            </div>
            <h3 className="text-sm font-semibold text-slate-900">{f.title}</h3>
            <p className="text-sm text-slate-600 mt-1">{f.description}</p>
            {f.page_url && (
              <div className="text-[11px] text-slate-500 mt-1 truncate">
                Page: <span className="font-mono text-slate-600">{f.page_url}</span>
              </div>
            )}
            <div className="mt-2 rounded bg-slate-50 border border-slate-200 px-3 py-2 text-xs text-slate-700 font-mono">
              Observed: {f.evidence?.observed || JSON.stringify(f.evidence)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
