"use client";

import { useEffect, useState } from "react";
import { Building2, Globe, MessageSquare, Package, Plus, Save, ShieldCheck, Sparkles, Target, Trash2 } from "lucide-react";
import { apiFetch, safeHref } from "@/lib/api";
import { Banner, type BannerMessage } from "@/components/ui/feedback";

interface Offering {
  name: string;
  category: string;
  url: string;
  target_audience: string;
  buyer_personas: string[];
  summary: string;
  pitch_hook: string;
  key_features: string[];
  benefits: string[];
  ideal_pain_points: string[];
  use_cases: string[];
  integrations_or_tech: string[];
  pricing_hint: string;
  cta_label: string;
}

interface CaseStudy {
  title: string;
  client_type: string;
  problem: string;
  solution: string;
  outcome: string;
  url: string;
}

interface ObjectionHandler {
  objection: string;
  response: string;
}

interface CompanyProfile {
  company_name: string;
  website_url: string;
  tagline: string;
  overview: string;
  value_proposition: string;
  headquarters: string;
  service_areas: string[];
  industries_served: string[];
  ideal_customer_profile: {
    company_size: string;
    target_roles: string[];
    buying_triggers: string[];
    disqualifiers: string[];
  };
  differentiators: string[];
  competitor_positioning: string;
  tech_stack: string[];
  pricing_summary: string;
  proof_points: string[];
  case_studies: CaseStudy[];
  objection_handlers: ObjectionHandler[];
  brand_voice: {
    tone: string;
    preferred_cta_style: string;
    avoid_phrases: string[];
  };
  contact_info: {
    email: string;
    phone: string;
    booking_url: string;
    social_links: string[];
  };
  do_not_claim: string[];
  offerings: Offering[];
  crawled_pages?: string[];
  sitemap_found?: boolean;
  last_scanned_at?: string;
  model_used?: string;
  schema_version?: number;
}

const EMPTY_PROFILE: CompanyProfile = {
  company_name: "",
  website_url: "",
  tagline: "",
  overview: "",
  value_proposition: "",
  headquarters: "",
  service_areas: [],
  industries_served: [],
  ideal_customer_profile: { company_size: "", target_roles: [], buying_triggers: [], disqualifiers: [] },
  differentiators: [],
  competitor_positioning: "",
  tech_stack: [],
  pricing_summary: "",
  proof_points: [],
  case_studies: [],
  objection_handlers: [],
  brand_voice: { tone: "Consultative, clear, practical, no hype", preferred_cta_style: "Low-friction walkthrough or 1-page breakdown", avoid_phrases: [] },
  contact_info: { email: "", phone: "", booking_url: "", social_links: [] },
  do_not_claim: [],
  offerings: [],
};

const TABS = [
  { id: "overview", label: "Overview & Voice", icon: Building2 },
  { id: "offerings", label: "Offerings Catalog", icon: Package },
  { id: "icp", label: "ICP & Positioning", icon: Target },
  { id: "proof", label: "Proof & Case Studies", icon: ShieldCheck },
  { id: "objections", label: "Objections & Sources", icon: MessageSquare },
] as const;

type TabId = (typeof TABS)[number]["id"];

const toCsv = (arr?: string[]) => (arr || []).join(", ");
const fromCsv = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

function normalizeLoaded(d: any): CompanyProfile {
  return {
    ...EMPTY_PROFILE,
    ...d,
    ideal_customer_profile: { ...EMPTY_PROFILE.ideal_customer_profile, ...(d?.ideal_customer_profile || {}) },
    brand_voice: { ...EMPTY_PROFILE.brand_voice, ...(d?.brand_voice || {}) },
    contact_info: { ...EMPTY_PROFILE.contact_info, ...(d?.contact_info || {}) },
    offerings: (d?.offerings || []).map((o: any) => ({
      name: "", category: "service", url: "", target_audience: "", buyer_personas: [],
      summary: "", pitch_hook: "", key_features: [], benefits: [], ideal_pain_points: [],
      use_cases: [], integrations_or_tech: [], pricing_hint: "", cta_label: "",
      ...o,
    })),
    case_studies: d?.case_studies || [],
    objection_handlers: d?.objection_handlers || [],
  };
}

export function CompanyBrainCard() {
  const [profile, setProfile] = useState<CompanyProfile>(EMPTY_PROFILE);
  const [tab, setTab] = useState<TabId>("overview");
  const [scanUrl, setScanUrl] = useState("");
  const [scanning, setScanning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<BannerMessage | null>(null);

  useEffect(() => {
    apiFetch<CompanyProfile>("/settings/company-profile")
      .then((d) => {
        if (d && (d.company_name || d.website_url || (d.offerings || []).length > 0)) {
          const norm = normalizeLoaded(d);
          setProfile(norm);
          setScanUrl(norm.website_url || "");
        }
      })
      .catch(() => {});
  }, []);

  const handleScan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!scanUrl.trim()) return;
    setScanning(true);
    setNotice(null);
    try {
      const res = await apiFetch<CompanyProfile>("/settings/company-profile/scan", {
        method: "POST",
        body: JSON.stringify({ website_url: scanUrl.trim(), max_subpages: 10 }),
      });
      const norm = normalizeLoaded(res);
      setProfile(norm);
      setScanUrl(norm.website_url || scanUrl.trim());
      setNotice({
        tone: "success",
        text: `Deep scan complete: ${(norm.crawled_pages || []).length} pages analyzed${norm.sitemap_found ? " (via sitemap.xml)" : ""} · ${norm.offerings.length} offerings, ${norm.case_studies.length} case studies, ${norm.objection_handlers.length} objection handlers extracted via ${norm.model_used || "agent"}.`,
      });
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message || "Could not scan website." });
    } finally {
      setScanning(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const saved = await apiFetch<CompanyProfile>("/settings/company-profile", {
        method: "PUT",
        body: JSON.stringify(profile),
      });
      setProfile(normalizeLoaded(saved));
      setNotice({ tone: "success", text: "Detailed Company Brain saved. All outreach & research agents use this context automatically." });
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message || "Could not save profile." });
    } finally {
      setSaving(false);
    }
  };

  const updateOffering = (idx: number, patch: Partial<Offering>) =>
    setProfile((prev) => ({ ...prev, offerings: prev.offerings.map((o, i) => (i === idx ? { ...o, ...patch } : o)) }));

  const addOffering = () =>
    setProfile((prev) => ({
      ...prev,
      offerings: [...prev.offerings, {
        name: "", category: "product", url: "", target_audience: "", buyer_personas: [],
        summary: "", pitch_hook: "", key_features: [], benefits: [], ideal_pain_points: [],
        use_cases: [], integrations_or_tech: [], pricing_hint: "", cta_label: "",
      }],
    }));

  const hasData = Boolean(profile.company_name || profile.offerings.length > 0 || profile.overview);

  return (
    <div className="card p-5 space-y-4 border-primary/25">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground inline-flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" aria-hidden="true" />
            Company Brain — Detailed Positioning &amp; Product Knowledge
          </h2>
          <p className="text-xs text-muted mt-0.5">
            Paste any company URL (yours today or a client&apos;s tomorrow). Our agent reads the sitemap + up to 10 core product/service pages to learn your offerings, buyer personas, hooks, case studies, objections, and voice.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
          {profile.offerings.length > 0 && <span className="rounded-md bg-primary/10 text-primary px-2 py-0.5 font-semibold">{profile.offerings.length} offerings</span>}
          {profile.crawled_pages && profile.crawled_pages.length > 0 && <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium">{profile.crawled_pages.length} pages</span>}
          {profile.last_scanned_at && <span>Updated {new Date(profile.last_scanned_at).toLocaleDateString()}</span>}
        </div>
      </div>

      <form onSubmit={handleScan} className="flex flex-col sm:flex-row gap-2">
        <label htmlFor="company-scan-url" className="sr-only">Company website URL</label>
        <div className="relative flex-1">
          <Globe className="h-4 w-4 text-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" aria-hidden="true" />
          <input
            id="company-scan-url"
            className="input pl-9 text-sm"
            placeholder="https://www.akainnovations.com"
            value={scanUrl}
            onChange={(e) => setScanUrl(e.target.value)}
            required
          />
        </div>
        <button type="submit" disabled={scanning} className="btn-primary text-xs px-4 shrink-0 min-h-[40px]">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          {scanning ? "Deep-scanning up to 11 pages…" : "Deep Scan Website"}
        </button>
      </form>

      <Banner message={notice} onDismiss={() => setNotice(null)} />

      {hasData && (
        <div className="space-y-4 pt-2 border-t border-border">
          <div className="flex gap-1 border-b border-border overflow-x-auto" role="tablist" aria-label="Company Brain sections">
            {TABS.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={tab === id}
                onClick={() => setTab(id)}
                className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold whitespace-nowrap border-b-2 transition-colors ${
                  tab === id ? "border-primary text-primary" : "border-transparent text-muted hover:text-foreground"
                }`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                {label}
                {id === "offerings" && ` (${profile.offerings.length})`}
                {id === "proof" && profile.case_studies.length > 0 && ` (${profile.case_studies.length})`}
              </button>
            ))}
          </div>

          {tab === "overview" && (
            <div className="space-y-3">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="cp-name" className="label">Company Name</label>
                  <input id="cp-name" className="input text-xs" value={profile.company_name} onChange={(e) => setProfile({ ...profile, company_name: e.target.value })} />
                </div>
                <div>
                  <label htmlFor="cp-tagline" className="label">Tagline / Positioning</label>
                  <input id="cp-tagline" className="input text-xs" value={profile.tagline} onChange={(e) => setProfile({ ...profile, tagline: e.target.value })} />
                </div>
              </div>
              <div>
                <label htmlFor="cp-valprop" className="label">Core Value Proposition</label>
                <input id="cp-valprop" className="input text-xs" value={profile.value_proposition} onChange={(e) => setProfile({ ...profile, value_proposition: e.target.value })} placeholder="One clear sentence explaining why buyers choose you" />
              </div>
              <div>
                <label htmlFor="cp-overview" className="label">What We Do (Detailed Overview)</label>
                <textarea id="cp-overview" className="input text-xs min-h-[82px]" value={profile.overview} onChange={(e) => setProfile({ ...profile, overview: e.target.value })} />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div>
                  <label htmlFor="cp-hq" className="label">Headquarters</label>
                  <input id="cp-hq" className="input text-xs" value={profile.headquarters} onChange={(e) => setProfile({ ...profile, headquarters: e.target.value })} />
                </div>
                <div>
                  <label htmlFor="cp-areas" className="label">Service Areas</label>
                  <input id="cp-areas" className="input text-xs" value={toCsv(profile.service_areas)} onChange={(e) => setProfile({ ...profile, service_areas: fromCsv(e.target.value) })} placeholder="Lucknow, Pan-India, Global" />
                </div>
                <div>
                  <label htmlFor="cp-pricing" className="label">Pricing Summary</label>
                  <input id="cp-pricing" className="input text-xs" value={profile.pricing_summary} onChange={(e) => setProfile({ ...profile, pricing_summary: e.target.value })} placeholder="Custom quote / plans if public" />
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 rounded-xl border border-border bg-slate-50/70 p-3">
                <div>
                  <label htmlFor="cp-tone" className="label">Brand Voice / Tone</label>
                  <input id="cp-tone" className="input text-xs" value={profile.brand_voice.tone} onChange={(e) => setProfile({ ...profile, brand_voice: { ...profile.brand_voice, tone: e.target.value } })} />
                </div>
                <div>
                  <label htmlFor="cp-cta" className="label">Preferred CTA Style</label>
                  <input id="cp-cta" className="input text-xs" value={profile.brand_voice.preferred_cta_style} onChange={(e) => setProfile({ ...profile, brand_voice: { ...profile.brand_voice, preferred_cta_style: e.target.value } })} />
                </div>
                <div className="md:col-span-2">
                  <label htmlFor="cp-avoid" className="label">Phrases to Avoid in Emails (comma-separated)</label>
                  <input id="cp-avoid" className="input text-xs" value={toCsv(profile.brand_voice.avoid_phrases)} onChange={(e) => setProfile({ ...profile, brand_voice: { ...profile.brand_voice, avoid_phrases: fromCsv(e.target.value) } })} placeholder="I hope this finds you well, game-changer, synergy" />
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div>
                  <label htmlFor="cp-email" className="label">Public Contact Email</label>
                  <input id="cp-email" className="input text-xs" value={profile.contact_info.email} onChange={(e) => setProfile({ ...profile, contact_info: { ...profile.contact_info, email: e.target.value } })} />
                </div>
                <div>
                  <label htmlFor="cp-phone" className="label">Public Phone</label>
                  <input id="cp-phone" className="input text-xs" value={profile.contact_info.phone} onChange={(e) => setProfile({ ...profile, contact_info: { ...profile.contact_info, phone: e.target.value } })} />
                </div>
                <div>
                  <label htmlFor="cp-socials" className="label">Social Links (comma-separated)</label>
                  <input id="cp-socials" className="input text-xs" value={toCsv(profile.contact_info.social_links)} onChange={(e) => setProfile({ ...profile, contact_info: { ...profile.contact_info, social_links: fromCsv(e.target.value) } })} />
                </div>
              </div>
            </div>
          )}

          {tab === "offerings" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-xs text-muted">Agents match the single best offering below to each prospect using industry, personas, pain points &amp; audit findings.</p>
                <button type="button" onClick={addOffering} className="btn-secondary text-xs py-1.5 px-2.5 shrink-0">
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" /> Add Offering
                </button>
              </div>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                {profile.offerings.map((off, idx) => (
                  <div key={idx} className="rounded-xl border border-border bg-slate-50/70 p-3.5 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <input aria-label={`Offering ${idx + 1} name`} className="input text-xs font-semibold py-1.5" placeholder="Offering Name (e.g. SkoolConnect)" value={off.name} onChange={(e) => updateOffering(idx, { name: e.target.value })} />
                      <input aria-label="Category" className="input text-xs py-1.5 w-28" placeholder="product/saas" value={off.category} onChange={(e) => updateOffering(idx, { category: e.target.value })} />
                      <button type="button" onClick={() => setProfile((p) => ({ ...p, offerings: p.offerings.filter((_, i) => i !== idx) }))} aria-label={`Remove ${off.name || "offering"}`} className="p-2 text-rose-600 hover:bg-rose-50 rounded-lg">
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <input aria-label="Target audience" className="input text-xs py-1.5" placeholder="Target audience" value={off.target_audience} onChange={(e) => updateOffering(idx, { target_audience: e.target.value })} />
                      <input aria-label="Buyer personas" className="input text-xs py-1.5" placeholder="Buyer personas (Principal, Owner)" value={toCsv(off.buyer_personas)} onChange={(e) => updateOffering(idx, { buyer_personas: fromCsv(e.target.value) })} />
                    </div>
                    <input aria-label="Pitch hook" className="input text-xs py-1.5 border-primary/30" placeholder="Sharp 1-line pitch hook" value={off.pitch_hook} onChange={(e) => updateOffering(idx, { pitch_hook: e.target.value })} />
                    <textarea aria-label="Summary" className="input text-xs min-h-[54px]" placeholder="Summary of what this offering does" value={off.summary} onChange={(e) => updateOffering(idx, { summary: e.target.value })} />
                    <input aria-label="Key features" className="input text-xs py-1.5" placeholder="Key features/modules (comma-separated)" value={toCsv(off.key_features)} onChange={(e) => updateOffering(idx, { key_features: fromCsv(e.target.value) })} />
                    <input aria-label="Benefits" className="input text-xs py-1.5" placeholder="Concrete benefits/outcomes (comma-separated)" value={toCsv(off.benefits)} onChange={(e) => updateOffering(idx, { benefits: fromCsv(e.target.value) })} />
                    <input aria-label="Pain points solved" className="input text-xs py-1.5" placeholder="Pain points solved (comma-separated)" value={toCsv(off.ideal_pain_points)} onChange={(e) => updateOffering(idx, { ideal_pain_points: fromCsv(e.target.value) })} />
                    <input aria-label="Use cases" className="input text-xs py-1.5" placeholder="Use cases (comma-separated)" value={toCsv(off.use_cases)} onChange={(e) => updateOffering(idx, { use_cases: fromCsv(e.target.value) })} />
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <input aria-label="Offering URL" className="input text-xs py-1.5" placeholder="https://..." value={off.url} onChange={(e) => updateOffering(idx, { url: e.target.value })} />
                      <input aria-label="CTA label" className="input text-xs py-1.5" placeholder="CTA (e.g. 15-min demo)" value={off.cta_label} onChange={(e) => updateOffering(idx, { cta_label: e.target.value })} />
                    </div>
                    <input aria-label="Pricing hint" className="input text-xs py-1.5" placeholder="Pricing hint (only if public)" value={off.pricing_hint} onChange={(e) => updateOffering(idx, { pricing_hint: e.target.value })} />
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "icp" && (
            <div className="space-y-3">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="cp-industries" className="label">Industries Served</label>
                  <input id="cp-industries" className="input text-xs" value={toCsv(profile.industries_served)} onChange={(e) => setProfile({ ...profile, industries_served: fromCsv(e.target.value) })} />
                </div>
                <div>
                  <label htmlFor="cp-size" className="label">Ideal Company Size / Stage</label>
                  <input id="cp-size" className="input text-xs" value={profile.ideal_customer_profile.company_size} onChange={(e) => setProfile({ ...profile, ideal_customer_profile: { ...profile.ideal_customer_profile, company_size: e.target.value } })} />
                </div>
                <div>
                  <label htmlFor="cp-roles" className="label">Target Decision-Maker Roles</label>
                  <input id="cp-roles" className="input text-xs" value={toCsv(profile.ideal_customer_profile.target_roles)} onChange={(e) => setProfile({ ...profile, ideal_customer_profile: { ...profile.ideal_customer_profile, target_roles: fromCsv(e.target.value) } })} />
                </div>
                <div>
                  <label htmlFor="cp-triggers" className="label">Buying Triggers</label>
                  <input id="cp-triggers" className="input text-xs" value={toCsv(profile.ideal_customer_profile.buying_triggers)} onChange={(e) => setProfile({ ...profile, ideal_customer_profile: { ...profile.ideal_customer_profile, buying_triggers: fromCsv(e.target.value) } })} />
                </div>
              </div>
              <div>
                <label htmlFor="cp-disq" className="label">Disqualifiers (Who NOT to pitch)</label>
                <input id="cp-disq" className="input text-xs" value={toCsv(profile.ideal_customer_profile.disqualifiers)} onChange={(e) => setProfile({ ...profile, ideal_customer_profile: { ...profile.ideal_customer_profile, disqualifiers: fromCsv(e.target.value) } })} />
              </div>
              <div>
                <label htmlFor="cp-diff" className="label">Key Differentiators</label>
                <textarea id="cp-diff" className="input text-xs min-h-[60px]" value={toCsv(profile.differentiators)} onChange={(e) => setProfile({ ...profile, differentiators: fromCsv(e.target.value) })} />
              </div>
              <div>
                <label htmlFor="cp-comp" className="label">Positioning vs Traditional Alternatives</label>
                <textarea id="cp-comp" className="input text-xs min-h-[64px]" value={profile.competitor_positioning} onChange={(e) => setProfile({ ...profile, competitor_positioning: e.target.value })} />
              </div>
            </div>
          )}

          {tab === "proof" && (
            <div className="space-y-3">
              <div>
                <label htmlFor="cp-proof" className="label">Verified Proof Points (comma-separated — only facts backed by site)</label>
                <textarea id="cp-proof" className="input text-xs min-h-[60px]" value={toCsv(profile.proof_points)} onChange={(e) => setProfile({ ...profile, proof_points: fromCsv(e.target.value) })} />
              </div>
              <div>
                <label htmlFor="cp-stack" className="label">Tech Stack &amp; Platforms</label>
                <input id="cp-stack" className="input text-xs" value={toCsv(profile.tech_stack)} onChange={(e) => setProfile({ ...profile, tech_stack: fromCsv(e.target.value) })} />
              </div>
              <div>
                <label htmlFor="cp-dnc" className="label">Guardrails — Never Claim (Do Not Hallucinate)</label>
                <textarea id="cp-dnc" className="input text-xs min-h-[54px]" value={toCsv(profile.do_not_claim)} onChange={(e) => setProfile({ ...profile, do_not_claim: fromCsv(e.target.value) })} />
              </div>
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="label mb-0">Case Studies ({profile.case_studies.length})</span>
                  <button
                    type="button"
                    onClick={() => setProfile((p) => ({ ...p, case_studies: [...p.case_studies, { title: "", client_type: "", problem: "", solution: "", outcome: "", url: "" }] }))}
                    className="btn-secondary text-xs py-1 px-2"
                  >
                    <Plus className="h-3 w-3" aria-hidden="true" /> Add Case Study
                  </button>
                </div>
                {profile.case_studies.map((cs, idx) => (
                  <div key={idx} className="rounded-xl border border-border bg-slate-50/70 p-3 grid grid-cols-1 md:grid-cols-2 gap-2">
                    <input aria-label="Case study title" className="input text-xs py-1.5 font-semibold" placeholder="Title" value={cs.title} onChange={(e) => setProfile((p) => ({ ...p, case_studies: p.case_studies.map((x, i) => i === idx ? { ...x, title: e.target.value } : x) }))} />
                    <div className="flex gap-2">
                      <input aria-label="Client type" className="input text-xs py-1.5" placeholder="Client type" value={cs.client_type} onChange={(e) => setProfile((p) => ({ ...p, case_studies: p.case_studies.map((x, i) => i === idx ? { ...x, client_type: e.target.value } : x) }))} />
                      <button type="button" onClick={() => setProfile((p) => ({ ...p, case_studies: p.case_studies.filter((_, i) => i !== idx) }))} aria-label="Remove case study" className="p-2 text-rose-600 hover:bg-rose-50 rounded-lg"><Trash2 className="h-3.5 w-3.5" aria-hidden="true" /></button>
                    </div>
                    <input aria-label="Problem" className="input text-xs py-1.5" placeholder="Problem" value={cs.problem} onChange={(e) => setProfile((p) => ({ ...p, case_studies: p.case_studies.map((x, i) => i === idx ? { ...x, problem: e.target.value } : x) }))} />
                    <input aria-label="Outcome" className="input text-xs py-1.5" placeholder="Outcome" value={cs.outcome} onChange={(e) => setProfile((p) => ({ ...p, case_studies: p.case_studies.map((x, i) => i === idx ? { ...x, outcome: e.target.value } : x) }))} />
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "objections" && (
            <div className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="label mb-0">Objection Handlers ({profile.objection_handlers.length})</span>
                  <button
                    type="button"
                    onClick={() => setProfile((p) => ({ ...p, objection_handlers: [...p.objection_handlers, { objection: "", response: "" }] }))}
                    className="btn-secondary text-xs py-1 px-2"
                  >
                    <Plus className="h-3 w-3" aria-hidden="true" /> Add Objection
                  </button>
                </div>
                {profile.objection_handlers.map((ob, idx) => (
                  <div key={idx} className="rounded-xl border border-border bg-slate-50/70 p-3 space-y-2">
                    <div className="flex gap-2">
                      <input aria-label="Objection" className="input text-xs py-1.5 font-medium" placeholder="Common objection (e.g. Already using Excel)" value={ob.objection} onChange={(e) => setProfile((p) => ({ ...p, objection_handlers: p.objection_handlers.map((x, i) => i === idx ? { ...x, objection: e.target.value } : x) }))} />
                      <button type="button" onClick={() => setProfile((p) => ({ ...p, objection_handlers: p.objection_handlers.filter((_, i) => i !== idx) }))} aria-label="Remove objection" className="p-2 text-rose-600 hover:bg-rose-50 rounded-lg"><Trash2 className="h-3.5 w-3.5" aria-hidden="true" /></button>
                    </div>
                    <textarea aria-label="Response" className="input text-xs min-h-[50px]" placeholder="Calm, factual response" value={ob.response} onChange={(e) => setProfile((p) => ({ ...p, objection_handlers: p.objection_handlers.map((x, i) => i === idx ? { ...x, response: e.target.value } : x) }))} />
                  </div>
                ))}
              </div>

              {(profile.crawled_pages || []).length > 0 && (
                <div className="rounded-xl border border-border bg-slate-50/70 p-3 space-y-1.5">
                  <div className="label mb-0">Source Pages Analyzed ({profile.crawled_pages?.length})</div>
                  <ul className="space-y-1 text-xs">
                    {profile.crawled_pages?.map((u, idx) => (
                      <li key={idx}>
                        {safeHref(u) ? (
                          <a href={safeHref(u)!} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline break-all">{u}</a>
                        ) : (
                          <span className="text-muted break-all">{u}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-border">
            <span className="text-[11px] text-muted">
              {profile.model_used ? `Extracted with ${profile.model_used} · Schema v${profile.schema_version || 2}` : "Manual Company Brain"}
            </span>
            <button type="button" onClick={handleSave} disabled={saving} className="btn-primary text-xs px-4 min-h-[38px]">
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              {saving ? "Saving…" : "Save Company Brain"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
