"use client";

import { useEffect, useState } from "react";
import { Search, Sparkles } from "lucide-react";
import { apiFetch, formatLabel } from "@/lib/api";
import { PageHeader, StatusBadge } from "@/components/ui/status-badge";

export default function DiscoveryPage() {
  const [jobs, setJobs] = useState<any[]>([]);
  const [provider, setProvider] = useState("openstreetmap");
  const [query, setQuery] = useState("dermatologist clinic");
  const [location, setLocation] = useState("Lucknow");
  const [specialty, setSpecialty] = useState("dermatology");
  const [limit, setLimit] = useState(10);
  const [nlPrompt, setNlPrompt] = useState("");
  const [nlPlan, setNlPlan] = useState<any | null>(null);
  const [nlBusy, setNlBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const load = () => apiFetch<any[]>("/discovery/jobs").then(setJobs).catch(() => {});
  useEffect(() => { load(); }, []);

  const handleNlSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!nlPrompt.trim()) return;
    setNlBusy(true);
    setMsg("");
    setNlPlan(null);
    try {
      const res = await apiFetch<any>("/discovery/nl-search", {
        method: "POST",
        body: JSON.stringify({ prompt: nlPrompt.trim(), provider: "auto", limit_per_query: 6 }),
      });
      setNlPlan(res);
      setMsg(
        `AI Discovery (${(res.providers_used || []).join(", ")}${res.fallback_triggered ? " + ddgs fallback" : ""}): ` +
        `${res.discovered_count} found, ${res.created_count} added, ${res.duplicate_count} duplicates skipped.`
      );
      await load();
    } catch (err: any) {
      setMsg(err.message);
    } finally {
      setNlBusy(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const res = await apiFetch<any>("/discovery/search", {
        method: "POST",
        body: JSON.stringify({ provider, query, location, specialty, limit }),
      });
      setMsg(`Discovery completed: ${res.discovered_count} found, ${res.created_count} added, ${res.duplicate_count} duplicates skipped.`);
      await load();
    } catch (err: any) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader
        title="Lead Discovery"
        description="Search healthcare businesses across replaceable providers with deduplication and source provenance."
      />

      <form onSubmit={handleNlSearch} className="card p-4 mb-4 space-y-2.5 border-teal-200 bg-brand-50/30">
        <div className="flex items-center gap-2 text-xs font-semibold text-brand-800 uppercase">
          <Sparkles className="h-3.5 w-3.5" />
          AI Natural-Language Prospecting (LangGraph Market Researcher)
        </div>
        <div className="flex flex-col md:flex-row gap-2">
          <input
            className="input flex-1"
            placeholder='e.g. "Find dermatology and dental clinics in Lucknow that need modern websites"'
            value={nlPrompt}
            onChange={(e) => setNlPrompt(e.target.value)}
            required
          />
          <button type="submit" disabled={nlBusy} className="btn-primary whitespace-nowrap">
            <Sparkles className="h-4 w-4" />
            {nlBusy ? "Researching..." : "Ask AI & Discover"}
          </button>
        </div>
        {nlPlan && (
          <div className="rounded bg-white border border-slate-200 p-3 text-xs space-y-1">
            <div className="font-semibold text-slate-900">ICP Plan · {nlPlan.plan?.service_offering}</div>
            <p className="text-slate-600">{nlPlan.plan?.ideal_customer_profile}</p>
            <div className="text-slate-500">
              Queries run: <span className="font-mono text-slate-700">{(nlPlan.queries_executed || []).join(" · ")}</span>
            </div>
          </div>
        )}
      </form>

      <form onSubmit={handleSearch} className="card p-4 mb-5 grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
        <div>
          <label className="label">Provider</label>
          <select className="input" value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="openstreetmap">OpenStreetMap (Overpass, $0)</option>
            <option value="duckduckgo">DuckDuckGo Web Search ($0)</option>
            <option value="exa">Exa Semantic ($10/mo free)</option>
            <option value="apify">Apify Google Maps ($5/mo free)</option>
            <option value="google_places">Google Places (API key)</option>
          </select>
        </div>
        <div>
          <label className="label">Search query</label>
          <input className="input" value={query} onChange={(e) => setQuery(e.target.value)} required />
        </div>
        <div>
          <label className="label">City / location</label>
          <input className="input" value={location} onChange={(e) => setLocation(e.target.value)} required />
        </div>
        <div>
          <label className="label">Specialty</label>
          <select className="input" value={specialty} onChange={(e) => setSpecialty(e.target.value)}>
            <option value="dermatology">Dermatology</option>
            <option value="plastic_surgery">Plastic Surgery</option>
            <option value="dental">Dental</option>
            <option value="orthopedics">Orthopedics</option>
            <option value="ophthalmology">Ophthalmology</option>
            <option value="cardiology">Cardiology</option>
            <option value="pharmacy">Pharmacy / Medical Store</option>
          </select>
        </div>
        <div>
          <button type="submit" disabled={busy} className="btn-primary w-full">
            <Search className="h-4 w-4" />
            {busy ? "Searching..." : "Run Discovery"}
          </button>
        </div>
        <div className="md:col-span-5 flex items-center justify-between text-xs text-slate-500">
          <span>Max results per run: <input type="number" min={1} max={30} value={limit} onChange={(e) => setLimit(Number(e.target.value))} className="w-16 ml-1 border border-slate-300 rounded px-1.5 py-0.5 text-slate-800" /></span>
          <span>All discovered records are normalized and checked against existing domains, names, and phone numbers.</span>
        </div>
      </form>

      {msg && <div className="mb-4 rounded-md bg-brand-50 border border-teal-200 px-3 py-2 text-xs text-brand-800">{msg}</div>}

      <div className="card overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 text-sm font-semibold text-slate-900">Discovery History</div>
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-600 uppercase">
            <tr>
              <th className="px-4 py-2.5">Query</th>
              <th className="px-4 py-2.5">Location</th>
              <th className="px-4 py-2.5">Provider</th>
              <th className="px-4 py-2.5 text-right">Found</th>
              <th className="px-4 py-2.5 text-right">Added</th>
              <th className="px-4 py-2.5 text-right">Duplicates</th>
              <th className="px-4 py-2.5">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {jobs.map((j) => (
              <tr key={j.id}>
                <td className="px-4 py-2.5 font-medium text-slate-900">{j.query}</td>
                <td className="px-4 py-2.5 text-slate-600">{j.location}</td>
                <td className="px-4 py-2.5 text-slate-600">{formatLabel(j.provider)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{j.discovered_count}</td>
                <td className="px-4 py-2.5 text-right tabular-nums font-medium text-emerald-700">{j.created_count}</td>
                <td className="px-4 py-2.5 text-right tabular-nums text-slate-500">{j.duplicate_count}</td>
                <td className="px-4 py-2.5"><StatusBadge value={j.status} /></td>
              </tr>
            ))}
            {jobs.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">No discovery jobs run yet.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
