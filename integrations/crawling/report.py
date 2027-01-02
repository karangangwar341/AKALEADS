from __future__ import annotations

from html import escape
from typing import Any


def render_audit_html_report(audit: dict[str, Any]) -> str:
    """
    Render a clean, self-contained printable HTML audit report.
    All crawled/untrusted strings are HTML-escaped to prevent XSS.
    """
    biz = escape(str(audit.get("business_name") or "Business"))
    target_url = escape(str(audit.get("target_url") or ""))
    status = escape(str(audit.get("status") or "unknown").upper())
    score = audit.get("overall_score")
    score_str = f"{score}/100" if score is not None else "N/A"
    pages_crawled = int(audit.get("pages_crawled") or 0)
    recommended = escape(str(audit.get("recommended_service") or ""))
    summary = escape(str(audit.get("summary") or ""))

    category_rows = []
    for cat, val in (audit.get("category_scores") or {}).items():
        pct = max(0.0, min(100.0, float(val)))
        cat_label = escape(cat.replace("_", " ").title())
        category_rows.append(
            f'<div class="cat-row"><div class="cat-head"><span>{cat_label}</span>'
            f'<span>{val}/100</span></div><div class="bar"><div class="fill" style="width:{pct}%"></div></div></div>'
        )

    ps = (audit.get("page_metadata") or {}).get("pagespeed") or {}
    psi_html = ""
    if ps.get("lcp_ms") is not None or ps.get("performance_score") is not None:
        psi_html = (
            '<section><h2>Core Web Vitals (Mobile — Google Lighthouse)</h2><div class="grid4">'
            f'<div class="kpi"><small>Performance</small><strong>{escape(str(ps.get("performance_score", "—")))}</strong></div>'
            f'<div class="kpi"><small>SEO / A11y</small><strong>{escape(str(ps.get("seo_score", "—")))} / {escape(str(ps.get("accessibility_score", "—")))}</strong></div>'
            f'<div class="kpi"><small>LCP (ms)</small><strong>{escape(str(ps.get("lcp_ms", "—")))}</strong></div>'
            f'<div class="kpi"><small>CLS / INP</small><strong>{escape(str(ps.get("cls", "—")))} / {escape(str(ps.get("inp_ms", "—")))}ms</strong></div>'
            '</div></section>'
        )

    campaign_checks = (audit.get("page_metadata") or {}).get("campaign_checks") or []
    checks_html = ""
    if campaign_checks:
        found_cnt = sum(1 for c in campaign_checks if c.get("status") == "found")
        rows = []
        for c in campaign_checks:
            is_found = c.get("status") == "found"
            badge_cls = "found" if is_found else "high"
            badge_lbl = "FOUND" if is_found else "MISSING"
            lbl = escape(str(c.get("label") or ""))
            ev = escape(str(c.get("evidence") or ""))
            rec = escape(str(c.get("recommendation") or ""))
            rows.append(
                f'<div class="check-row"><div class="meta"><span class="badge {badge_cls}">{badge_lbl}</span>'
                f'<strong>{lbl}</strong></div><p class="sub" style="margin:4px 0 0">{ev}'
                + (f' — {rec}' if not is_found and rec else '')
                + '</p></div>'
            )
        camp_title = escape(str((audit.get("page_metadata") or {}).get("campaign_name") or "Campaign Requirements"))
        checks_html = f'<section><h2>Campaign &amp; Readiness Checklist — {camp_title} ({found_cnt}/{len(campaign_checks)} detected)</h2>{"".join(rows)}</section>'

    op = (audit.get("page_metadata") or {}).get("online_presence") or {}
    presence_html = ""
    if op:
        socials = ", ".join(escape(str(s.get("platform") or "")) for s in (op.get("social_profiles") or [])) or "None detected"
        dirs = ", ".join(escape(str(d.get("platform") or "")) for d in (op.get("directory_listings") or [])) or "None in top results"
        vis = op.get("search_visibility") or {}
        rank_txt = f"#{vis['official_site_rank']}" if vis.get("official_site_rank") else ("Not in top 8" if vis.get("status") == "checked" else "Not checked")
        dns_i = op.get("email_domain_trust") or {}
        email_txt = "Free webmail" if dns_i.get("uses_free_webmail") else ("Custom domain" if dns_i.get("email_type") == "custom_domain" else "Not listed")
        gbp = op.get("google_business") or {}
        gbp_txt = f"{gbp.get('rating', '—')}★ ({gbp.get('reviews_count', '—')} reviews)" if gbp.get("status") == "available" else "No Maps snapshot"
        presence_html = (
            f'<section><h2>Online Presence &amp; Digital Footprint (Score: {escape(str(op.get("score", "—")))}/100)</h2>'
            '<div class="grid4">'
            f'<div class="kpi"><small>Brand Search Rank</small><strong>{escape(rank_txt)}</strong></div>'
            f'<div class="kpi"><small>Social Profiles</small><strong style="font-size:13px">{socials}</strong></div>'
            f'<div class="kpi"><small>Email Trust</small><strong style="font-size:13px">{escape(email_txt)}</strong></div>'
            f'<div class="kpi"><small>Google Reviews</small><strong style="font-size:13px">{escape(gbp_txt)}</strong></div>'
            '</div>'
            f'<p class="sub" style="margin-top:8px"><strong>Directory Listings:</strong> {dirs}</p></section>'
        )

    finding_blocks = []
    for f in audit.get("findings") or []:
        sev = escape(str(f.get("severity") or "info").lower())
        cat = escape(str(f.get("category") or "").replace("_", " ").title())
        ftype = escape(str(f.get("fact_type") or "observed"))
        title = escape(str(f.get("title") or ""))
        desc = escape(str(f.get("description") or ""))
        purl = escape(str(f.get("page_url") or ""))
        conf = int(round(float(f.get("confidence") or 0) * 100))
        ev = f.get("evidence") or {}
        observed = escape(str(ev.get("observed") or ev))
        finding_blocks.append(
            f'<article class="finding">'
            f'<div class="meta"><span class="badge {sev}">{sev.upper()}</span>'
            f'<span>{cat}</span><span class="tag">{ftype}</span><span class="right">Confidence {conf}%</span></div>'
            f'<h3>{title}</h3><p>{desc}</p>'
            f'<div class="evidence"><strong>Evidence:</strong> {observed}<br><strong>Page:</strong> {purl}</div>'
            f'</article>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Website Audit Report — {biz}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 32px; }}
  .sheet {{ max-width: 860px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 32px; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 1px solid #e2e8f0; padding-bottom: 16px; margin-bottom: 24px; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  h2 {{ font-size: 15px; margin: 24px 0 12px; color: #0f172a; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; }}
  .sub {{ font-size: 13px; color: #475569; }}
  .brand {{ background: #0f766e; color: #fff; font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 4px; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
  .kpi {{ border: 1px solid #e2e8f0; border-radius: 6px; padding: 12px; }}
  .kpi small {{ display: block; font-size: 11px; color: #64748b; margin-bottom: 4px; }}
  .kpi strong {{ font-size: 18px; color: #0f172a; }}
  .cat-row {{ margin-bottom: 10px; }}
  .cat-head {{ display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px; color: #334155; }}
  .bar {{ height: 7px; background: #f1f5f9; border-radius: 4px; overflow: hidden; }}
  .fill {{ height: 100%; background: #0f766e; }}
  .finding {{ border: 1px solid #e2e8f0; border-radius: 6px; padding: 14px; margin-bottom: 12px; page-break-inside: avoid; }}
  .finding h3 {{ font-size: 14px; margin: 6px 0; }}
  .finding p {{ font-size: 13px; color: #475569; margin: 0 0 8px; }}
  .meta {{ display: flex; gap: 8px; align-items: center; font-size: 11px; color: #64748b; }}
  .right {{ margin-left: auto; }}
  .badge {{ padding: 2px 7px; border-radius: 99px; font-weight: 600; font-size: 10px; }}
  .badge.high {{ background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }}
  .badge.found {{ background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; }}
  .check-row {{ border: 1px solid #e2e8f0; border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; page-break-inside: avoid; }}
  .badge.medium {{ background: #fffbeb; color: #b45309; border: 1px solid #fde68a; }}
  .badge.low, .badge.info {{ background: #f1f5f9; color: #475569; border: 1px solid #e2e8f0; }}
  .tag {{ background: #f1f5f9; padding: 1px 6px; border-radius: 4px; }}
  .evidence {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11px; background: #f8fafc; border: 1px solid #e2e8f0; padding: 8px 10px; border-radius: 4px; color: #334155; }}
  footer {{ margin-top: 28px; padding-top: 12px; border-top: 1px solid #e2e8f0; font-size: 11px; color: #64748b; display: flex; justify-content: space-between; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .sheet {{ border: none; padding: 0; }} }}
</style>
</head>
<body>
  <div class="sheet">
    <header>
      <div>
        <h1>{biz} — Website Audit Report</h1>
        <div class="sub">{target_url}</div>
      </div>
      <span class="brand">AKA INNOVATIONS</span>
    </header>
    <div class="grid4">
      <div class="kpi"><small>Overall Score</small><strong>{escape(score_str)}</strong></div>
      <div class="kpi"><small>Pages Crawled</small><strong>{pages_crawled}</strong></div>
      <div class="kpi"><small>HTTPS / SSL</small><strong>{"Enabled" if audit.get("has_ssl") else "Missing"}</strong></div>
      <div class="kpi"><small>Status</small><strong>{status}</strong></div>
    </div>
    <section>
      <h2>Summary & Recommendation</h2>
      <p class="sub">{summary}</p>
      <p class="sub"><strong>Recommended Offering:</strong> {recommended}</p>
    </section>
    {psi_html}
    {checks_html}
    {presence_html}
    <section>
      <h2>Category Scores</h2>
      {"".join(category_rows) or '<p class="sub">No category scores recorded.</p>'}
    </section>
    <section>
      <h2>Evidence-Backed Findings ({len(finding_blocks)})</h2>
      {"".join(finding_blocks) or '<p class="sub">No material findings recorded.</p>'}
    </section>
    <footer>
      <span>Generated by AKA Growth Engine Website Auditor</span>
      <span>For internal review prior to external sharing</span>
    </footer>
  </div>
</body>
</html>"""
