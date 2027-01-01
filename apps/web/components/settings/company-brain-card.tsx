"use client";

import { useEffect, useState } from "react";
import { Globe, Plus, Save, Sparkles, Trash2 } from "lucide-react";
import { apiFetch, safeHref } from "@/lib/api";
import { Banner, type BannerMessage } from "@/components/ui/feedback";

interface Offering {
  name: string;
  category: string;
  url: string;
  target_audience: string;
  summary: string;
  key_features: string[];
  benefits: string[];
  ideal_pain_points: string[];
}

interface CompanyProfile {
  company_name: string;
  website_url: string;
  tagline: string;
  overview: string;
  industries_served: string[];
  differentiators: string[];
  proof_points: string[];
  offerings: Offering[];
  crawled_pages?: string[];
  last_scanned_at?: string;
  model_used?: string;
}

const EMPTY_PROFILE: CompanyProfile = {
  company_name: "",
  website_url: "",
  tagline: "",
  overview: "",
  industries_served: [],
  differentiators: [],
  proof_points: [],
  offerings: [],
};

export function CompanyBrainCard() {
  const [profile, setProfile] = useState<CompanyProfile>(EMPTY_PROFILE);
  const [scanUrl, setScanUrl] = useState("");
  const [scanning, setScanning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<BannerMessage | null>(null);

  useEffect(() => {
    apiFetch<CompanyProfile>("/settings/company-profile")
      .then((d) => {
        if (d && (d.company_name || d.website_url || (d.offerings || []).length > 0)) {
          setProfile({ ...EMPTY_PROFILE, ...d });
          setScanUrl(d.website_url || "");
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
        body: JSON.stringify({ website_url: scanUrl.trim(), max_subpages: 5 }),
      });
      setProfile({ ...EMPTY_PROFILE, ...res });
      setScanUrl(res.website_url || scanUrl.trim());
      setNotice({
        tone: "success",
        text: `Analyzed ${(res.crawled_pages || []).length} page(s) and extracted ${(res.offerings || []).length} offering(s) via ${res.model_used || "agent"}. Review & edit below anytime.`,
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
      setProfile({ ...EMPTY_PROFILE, ...saved });
      setNotice({ tone: "success", text: "Company Brain saved. All outreach & research agents will use these offerings automatically." });
    } catch (err: any) {
      setNotice({ tone: "error", text: err.message || "Could not save profile." });
    } finally {
      setSaving(false);
    }
  };

  const updateOffering = (idx: number, patch: Partial<Offering>) => {
    setProfile((prev) => ({
      ...prev,
      offerings: prev.offerings.map((o, i) => (i === idx ? { ...o, ...patch } : o)),
    }));
  };

  const addOffering = () => {
    setProfile((prev) => ({
      ...prev,
      offerings: [
        ...prev.offerings,
        { name: "", category: "product", url: "", target_audience: "", summary: "", key_features: [], benefits: [], ideal_pain_points: [] },
      ],
    }));
  };

  const removeOffering = (idx: number) => {
    setProfile((prev) => ({
      ...prev,
      offerings: prev.offerings.filter((_, i) => i !== idx),
    }));
  };

  return (
    <div className="card p-5 space-y-4 border-primary/25">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground inline-flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" aria-hidden="true" />
            Company Brain — Self-Configure by Website URL
          </h2>
          <p className="text-xs text-muted mt-0.5">
            Paste any company website link (e.g. <span className="font-mono">https://www.akainnovations.com</span>). Our agent crawls your site, learns your products, features &amp; positioning, and automatically matches the right offering inside every outreach draft.
          </p>
        </div>
        {profile.last_scanned_at && (
          <span className="text-[11px] text-muted">
            Last scanned: {new Date(profile.last_scanned_at).toLocaleString()}
          </span>
        )}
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
          {scanning ? "Scanning site & extracting offerings…" : "Analyze Website with Agent"}
        </button>
      </form>

      <Banner message={notice} onDismiss={() => setNotice(null)} />

      {(profile.company_name || profile.offerings.length > 0 || profile.overview) && (
        <div className="space-y-4 pt-2 border-t border-border">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label htmlFor="cp-name" className="label">Company Name</label>
              <input
                id="cp-name"
                className="input text-xs"
                value={profile.company_name}
                onChange={(e) => setProfile({ ...profile, company_name: e.target.value })}
              />
            </div>
            <div>
              <label htmlFor="cp-tagline" className="label">Tagline / Positioning</label>
              <input
                id="cp-tagline"
                className="input text-xs"
                value={profile.tagline}
                onChange={(e) => setProfile({ ...profile, tagline: e.target.value })}
              />
            </div>
          </div>
          <div>
            <label htmlFor="cp-overview" className="label">What We Do (Overview)</label>
            <textarea
              id="cp-overview"
              className="input text-xs min-h-[72px]"
              value={profile.overview}
              onChange={(e) => setProfile({ ...profile, overview: e.target.value })}
            />
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label htmlFor="cp-industries" className="label">Industries Served (comma-separated)</label>
              <input
                id="cp-industries"
                className="input text-xs"
                value={(profile.industries_served || []).join(", ")}
                onChange={(e) => setProfile({ ...profile, industries_served: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })}
              />
            </div>
            <div>
              <label htmlFor="cp-diff" className="label">Key Differentiators (comma-separated)</label>
              <input
                id="cp-diff"
                className="input text-xs"
                value={(profile.differentiators || []).join(", ")}
                onChange={(e) => setProfile({ ...profile, differentiators: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })}
              />
            </div>
          </div>

          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold uppercase tracking-wider text-muted">
                Products &amp; Services Catalog ({profile.offerings.length})
              </h3>
              <button type="button" onClick={addOffering} className="btn-secondary text-xs py-1 px-2.5">
                <Plus className="h-3.5 w-3.5" aria-hidden="true" /> Add Offering
              </button>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              {profile.offerings.map((off, idx) => (
                <div key={idx} className="rounded-xl border border-border bg-slate-50/70 p-3.5 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <input
                      aria-label={`Offering ${idx + 1} name`}
                      className="input text-xs font-semibold py-1.5"
                      placeholder="Product / Service Name (e.g. SkoolConnect)"
                      value={off.name}
                      onChange={(e) => updateOffering(idx, { name: e.target.value })}
                    />
                    <button
                      type="button"
                      onClick={() => removeOffering(idx)}
                      aria-label={`Remove ${off.name || "offering"}`}
                      className="p-2 text-rose-600 hover:bg-rose-50 rounded-lg"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <input
                      aria-label="Target audience"
                      className="input text-xs py-1.5"
                      placeholder="Target audience (e.g. Schools)"
                      value={off.target_audience}
                      onChange={(e) => updateOffering(idx, { target_audience: e.target.value })}
                    />
                    <input
                      aria-label="Offering URL"
                      className="input text-xs py-1.5"
                      placeholder="https://..."
                      value={off.url}
                      onChange={(e) => updateOffering(idx, { url: e.target.value })}
                    />
                  </div>
                  <textarea
                    aria-label="Summary"
                    className="input text-xs min-h-[54px]"
                    placeholder="Concise summary of what this offering does"
                    value={off.summary}
                    onChange={(e) => updateOffering(idx, { summary: e.target.value })}
                  />
                  <input
                    aria-label="Key features"
                    className="input text-xs py-1.5"
                    placeholder="Key features (comma-separated)"
                    value={(off.key_features || []).join(", ")}
                    onChange={(e) => updateOffering(idx, { key_features: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })}
                  />
                  <input
                    aria-label="Benefits"
                    className="input text-xs py-1.5"
                    placeholder="Customer benefits (comma-separated)"
                    value={(off.benefits || []).join(", ")}
                    onChange={(e) => updateOffering(idx, { benefits: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })}
                  />
                  {safeHref(off.url) && (
                    <a href={safeHref(off.url)!} target="_blank" rel="noopener noreferrer" className="text-[11px] text-primary hover:underline inline-block">
                      {off.url}
                    </a>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border">
            <span className="text-[11px] text-muted">
              {(profile.crawled_pages || []).length > 0
                ? `Source pages: ${(profile.crawled_pages || []).length} crawled`
                : "Manual profile"}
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
