"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { CheckCircle2, ExternalLink, Globe, ShieldAlert, ShieldCheck } from "lucide-react";
import { getToken, safeHref } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

function labelOf(s: string) {
  return (s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function SharedAuditReportPage() {
  const { token } = useParams<{ token: string }>();
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) return;
    const authToken = getToken();
    const qs =
      typeof window !== "undefined" && new URLSearchParams(window.location.search).get("preview") === "1"
        ? "?preview=1"
        : "";
    fetch(`${API_BASE}/public/audits/${encodeURIComponent(token)}${qs}`, {
      credentials: "include",
      headers: authToken ? { Authorization: `Bearer ${authToken}` } : undefined,
    })
      .then(async (r) => {
        const json = await r.json().catch(() => ({}));
        if (!r.ok || json.success === false) {
          throw new Error(json?.error?.message || "This audit link is invalid or has expired.");
        }
        setData(json.data);
      })
      .catch((e) => setError(e.message));
  }, [token]);

  if (error) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
        <div className="max-w-md w-full rounded-2xl border border-slate-800 bg-slate-900 p-8 text-center space-y-3">
          <img src="/logo.svg" alt="AKA Innovations" className="h-10 w-10 mx-auto" />
          <h1 className="text-lg font-semibold">Report Unavailable</h1>
          <p className="text-sm text-slate-400">{error}</p>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-300 flex items-center justify-center p-6">
        <div className="flex items-center gap-3 text-sm">
          <div className="h-5 w-5 rounded-full border-2 border-emerald-500 border-t-transparent animate-spin" />
          Loading website audit report…
        </div>
      </div>
    );
  }

  const psi = data.pagespeed || {};
  const score = data.overall_score;
  const campaignChecks: any[] = Array.isArray(data.campaign_checks) ? data.campaign_checks : [];
  const foundChecks = campaignChecks.filter((c) => c.status === "found").length;
  const op: any = data.online_presence || null;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 py-10 px-4 sm:px-6">
      <div className="max-w-4xl mx-auto space-y-6">
        {data.is_internal_preview && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2 text-xs text-amber-200 flex items-center justify-between gap-2">
            <span><strong>Internal Preview</strong> — your view is not counted and will not mark this outreach as opened.</span>
          </div>
        )}
        <header className="rounded-2xl border border-slate-800 bg-slate-900/90 p-6 flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-emerald-400">
              <img src="/logo.svg" alt="AKA Innovations" className="h-5 w-5" />
              AKA Innovations · Website Audit Report
            </div>
            <h1 className="text-2xl font-bold text-white">{data.business_name}</h1>
            {safeHref(data.target_url) ? (
              <a
                href={safeHref(data.target_url)!}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-sm text-slate-400 hover:text-emerald-400"
              >
                <Globe className="h-3.5 w-3.5" aria-hidden="true" /> {data.target_url} <ExternalLink className="h-3 w-3" aria-hidden="true" />
              </a>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-sm text-slate-400">
                <Globe className="h-3.5 w-3.5" aria-hidden="true" /> {data.target_url}
              </span>
            )}
          </div>
          <div className="text-right">
            <div className="text-xs uppercase text-slate-400">Overall Score</div>
            <div
              className={`text-4xl font-bold tabular-nums ${
                score == null ? "text-slate-400" : score >= 85 ? "text-emerald-400" : score >= 60 ? "text-amber-400" : "text-rose-400"
              }`}
            >
              {score ?? "—"}
              <span className="text-base text-slate-500">/100</span>
            </div>
          </div>
        </header>

        <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">HTTPS / SSL</div>
            <div className={`text-sm font-semibold mt-1 inline-flex items-center gap-1 ${data.has_ssl ? "text-emerald-400" : "text-rose-400"}`}>
              {data.has_ssl ? <ShieldCheck className="h-4 w-4" aria-hidden="true" /> : <ShieldAlert className="h-4 w-4" aria-hidden="true" />}
              {data.has_ssl ? "Enabled" : "Missing"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">Pages Reviewed</div>
            <div className="text-sm font-semibold mt-1 tabular-nums">{data.pages_crawled}</div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">Lighthouse Perf</div>
            <div className="text-sm font-semibold mt-1 tabular-nums">{psi.performance_score ?? "—"}</div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">Mobile LCP</div>
            <div className="text-sm font-semibold mt-1 tabular-nums">
              {psi.lcp_ms != null ? `${(psi.lcp_ms / 1000).toFixed(2)}s` : "—"}
            </div>
          </div>
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6 space-y-2">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">Executive Summary</h2>
          <p className="text-sm text-slate-300 leading-relaxed">{data.summary}</p>
          <p className="text-xs text-emerald-400 font-medium pt-1">
            Recommended Focus: {data.recommended_service}
          </p>
        </section>

        {campaignChecks.length > 0 && (
          <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
                  Online Presence &amp; Readiness Checklist
                </h2>
                {data.campaign_name && (
                  <p className="text-xs text-slate-400 mt-0.5">{data.campaign_name}</p>
                )}
              </div>
              <span className="text-xs font-semibold tabular-nums rounded-full border border-slate-700 bg-slate-800 px-3 py-1 text-slate-200">
                {foundChecks}/{campaignChecks.length} found
              </span>
            </div>
            <div className="space-y-2">
              {campaignChecks.map((c: any) => {
                const found = c.status === "found";
                return (
                  <div key={c.key || c.label} className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase border ${
                          found
                            ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                            : "bg-rose-500/15 text-rose-300 border-rose-500/30"
                        }`}
                      >
                        {found ? "Found" : "Missing"}
                      </span>
                      <span className="text-sm font-semibold text-white">{c.label}</span>
                    </div>
                    <p className="text-xs text-slate-400">{c.evidence}</p>
                    {!found && c.recommendation && (
                      <p className="text-xs text-slate-300">{c.recommendation}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {op && (
          <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
                  Online Presence &amp; Digital Footprint
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Brand search visibility, social profiles, directories, domain email trust &amp; reviews
                </p>
              </div>
              <span className="text-xs font-semibold tabular-nums rounded-full border border-slate-700 bg-slate-800 px-3 py-1 text-slate-200">
                {op.score ?? "—"}/100
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <div className="text-slate-400 mb-1">Brand Search Rank</div>
                <div className="font-semibold text-white">
                  {op.search_visibility?.official_site_rank
                    ? `#${op.search_visibility.official_site_rank} in top results`
                    : op.search_visibility?.status === "checked"
                    ? "Not in top 8"
                    : "Not checked"}
                </div>
                {op.search_visibility?.directory_outranks_site && (
                  <div className="text-[11px] text-amber-300 mt-0.5">Directories rank ahead</div>
                )}
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <div className="text-slate-400 mb-1">Social Profiles</div>
                {(op.social_profiles || []).length > 0 ? (
                  <div className="flex flex-wrap gap-1">
                    {op.social_profiles.map((s: any) => (
                      <span key={s.platform} className="rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 px-1.5 py-0.5 font-medium">
                        {s.platform}
                      </span>
                    ))}
                  </div>
                ) : (
                  <div className="font-semibold text-rose-300">None detected</div>
                )}
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <div className="text-slate-400 mb-1">Email &amp; Domain Trust</div>
                <div className="font-semibold text-white">
                  {op.email_domain_trust?.uses_free_webmail
                    ? "Free webmail"
                    : op.email_domain_trust?.email_type === "custom_domain"
                    ? "Custom domain"
                    : "Not listed"}
                </div>
                {op.email_domain_trust?.dns_status === "checked" && (
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    MX {op.email_domain_trust.has_mx ? "✓" : "✗"} · SPF {op.email_domain_trust.has_spf ? "✓" : "✗"} · DMARC {op.email_domain_trust.has_dmarc ? "✓" : "✗"}
                  </div>
                )}
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <div className="text-slate-400 mb-1">Google Reviews</div>
                {op.google_business?.status === "available" ? (
                  <div className="font-semibold text-white">
                    {op.google_business.rating ?? "—"}★ ({op.google_business.reviews_count ?? "—"})
                  </div>
                ) : (
                  <div className="text-slate-400">No snapshot yet</div>
                )}
              </div>
            </div>
            <div className="text-xs text-slate-400">
              <span className="font-medium text-slate-300">Directory listings:</span>{" "}
              {(op.directory_listings || []).length > 0
                ? op.directory_listings.map((d: any) => d.platform).join(", ")
                : "None detected in top results"}
            </div>
          </section>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6 space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">Category Breakdown</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            {Object.entries(data.category_scores || {}).map(([k, v]: [string, any]) => (
              <div key={k}>
                <div className="flex justify-between text-xs mb-1">
                  <span className="text-slate-300">{labelOf(k)}</span>
                  <span className="font-semibold tabular-nums">{v}/100</span>
                </div>
                <div className="h-2 rounded bg-slate-800 overflow-hidden">
                  <div className="h-full bg-emerald-500" style={{ width: `${Math.min(100, Number(v))}%` }} />
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
            Evidence-Backed Findings ({(data.findings || []).length})
          </h2>
          {(data.findings || []).length === 0 ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-emerald-400 inline-flex items-center justify-center gap-2 w-full">
              <CheckCircle2 className="h-4 w-4" /> No critical issues detected during this automated review.
            </div>
          ) : (
            (data.findings || []).map((f: any, idx: number) => (
              <div key={idx} className="rounded-xl border border-slate-800 bg-slate-900 p-4 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  <span
                    className={`rounded-full px-2 py-0.5 font-semibold uppercase ${
                      f.severity === "high"
                        ? "bg-rose-500/20 text-rose-300 border border-rose-500/30"
                        : f.severity === "medium"
                        ? "bg-amber-500/20 text-amber-300 border border-amber-500/30"
                        : "bg-slate-800 text-slate-300 border border-slate-700"
                    }`}
                  >
                    {f.severity}
                  </span>
                  <span className="uppercase text-slate-400">{labelOf(f.category)}</span>
                </div>
                <h3 className="text-sm font-semibold text-white">{f.title}</h3>
                <p className="text-xs text-slate-300">{f.description}</p>
                {f.observed && (
                  <div className="rounded-lg bg-slate-950 border border-slate-800 px-3 py-2 text-[11px] font-mono text-slate-400">
                    Observed: {f.observed}
                  </div>
                )}
              </div>
            ))
          )}
        </section>

        <footer className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-white">Prepared by AKA Innovations</div>
            <div className="text-xs text-emerald-200/80">
              Websites, custom software portals, speed optimization & automation.
            </div>
          </div>
          <a
            href="https://akainnovations.com"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs px-4 py-2 transition-colors"
          >
            Visit akainnovations.com <ExternalLink className="h-3.5 w-3.5" />
          </a>
        </footer>
      </div>
    </div>
  );
}
