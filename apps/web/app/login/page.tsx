"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  BarChart3,
  CheckCircle2,
  ChevronRight,
  Eye,
  EyeOff,
  Globe,
  Loader2,
  Megaphone,
  Shield,
  Users,
} from "lucide-react";
import { apiFetch, setAuth } from "@/lib/api";

const FEATURES = [
  { icon: Users, title: "Prospect Intelligence", description: "Deduplicated healthcare lead profiles" },
  { icon: Globe, title: "Website Auditor", description: "Evidence-backed technical inspections" },
  { icon: Megaphone, title: "Approval-Gated Outreach", description: "100% human-reviewed SHA-256 dispatch" },
  { icon: BarChart3, title: "Pipeline Analytics", description: "Campaign ROI & reply intelligence" },
];

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const data = await apiFetch<{ access_token: string; user: any }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setAuth(data.access_token, data.user);
      router.replace("/overview");
    } catch (err: any) {
      setError(err.message || "Invalid credentials. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-dashboard-mesh flex flex-col font-sans relative overflow-hidden">
      {/* Decorative Background Glows */}
      <div className="fixed inset-0 overflow-hidden pointer-events-none">
        <div className="absolute top-0 right-0 w-1/3 h-1/3 bg-primary/10 rounded-full blur-[110px] -translate-y-1/2 translate-x-1/2" />
        <div className="absolute bottom-0 left-0 w-1/3 h-1/3 bg-sky-400/10 rounded-full blur-[100px] translate-y-1/2 -translate-x-1/2" />
      </div>

      <div className="relative z-10 flex flex-col lg:flex-row flex-1 w-full">
        {/* LEFT SIDE: Branding & Value Prop */}
        <div className="hidden lg:flex w-full lg:w-1/2 flex-col justify-center px-12 xl:px-24 py-12">
          <div className="max-w-xl">
            <div className="flex items-center gap-3.5 mb-10 group">
              <img
                src="/logo.svg"
                alt="AKA Innovations"
                width={48}
                height={48}
                className="w-12 h-12 object-contain shrink-0 group-hover:scale-105 transition-transform"
              />
              <div>
                <h1 className="text-2xl font-bold text-foreground leading-none tracking-tight">
                  AKA Growth Engine
                </h1>
                <span className="text-[10px] uppercase tracking-[0.22em] font-bold text-primary">
                  Healthcare B2B Platform
                </span>
              </div>
            </div>

            <div className="space-y-6">
              <h2 className="text-4xl xl:text-5xl font-bold text-foreground tracking-tight leading-[1.1]">
                Business development <br />
                <span className="text-primary">made intelligent.</span>
              </h2>
              <p className="text-base xl:text-lg text-muted leading-relaxed max-w-md font-medium">
                The unified intelligence platform empowering AKA Innovations to discover, audit, and convert healthcare prospects with full human oversight.
              </p>

              <div className="grid grid-cols-2 gap-6 pt-8">
                {FEATURES.map((f, i) => (
                  <div key={i} className="flex gap-3.5 items-start">
                    <div className="mt-0.5 w-5 h-5 text-primary shrink-0">
                      <CheckCircle2 size={20} />
                    </div>
                    <div>
                      <h4 className="font-bold text-foreground text-sm">{f.title}</h4>
                      <p className="text-xs text-muted mt-0.5">{f.description}</p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* RIGHT SIDE: Login Form */}
        <div className="w-full lg:w-1/2 flex flex-col items-center justify-center px-4 sm:px-6 py-12 lg:bg-white/40 lg:backdrop-blur-sm lg:border-l border-border">
          {/* Mobile Logo */}
          <div className="flex items-center gap-3 mb-8 lg:hidden">
            <img
              src="/logo.svg"
              alt="AKA Innovations"
              width={40}
              height={40}
              className="w-10 h-10 object-contain shrink-0"
            />
            <div>
              <h1 className="text-xl font-bold text-foreground leading-none">AKA Growth Engine</h1>
              <span className="text-[9px] uppercase tracking-[0.22em] font-bold text-primary">
                Healthcare B2B
              </span>
            </div>
          </div>

          <div className="w-full max-w-md rounded-[24px] sm:rounded-[36px] border border-border shadow-modal bg-card p-6 sm:p-9">
            <div className="space-y-1.5 text-center pb-7">
              <h2 className="text-2xl font-bold text-foreground tracking-tight">Dashboard Login</h2>
              <p className="text-sm text-muted font-medium">Enter your work credentials to continue</p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-5">
              <div className="space-y-1.5">
                <label className="label" htmlFor="email">
                  Work Email
                </label>
                <input
                  id="email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@akainnovations.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="input h-12 bg-slate-50/70 focus:bg-card"
                  required
                />
              </div>

              <div className="space-y-1.5">
                <label className="label" htmlFor="password">
                  Password
                </label>
                <div className="relative">
                  <input
                    id="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="input h-12 pr-11 bg-slate-50/70 focus:bg-card"
                    required
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-muted hover:text-foreground p-1 transition-colors"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
              </div>

              {error && (
                <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-medium flex items-center gap-2">
                  <Shield className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>{error}</span>
                </div>
              )}

              <button
                type="submit"
                disabled={loading}
                className="btn-primary w-full h-12 text-sm sm:text-base shadow-lg shadow-primary/25"
              >
                {loading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>Verifying...</span>
                  </>
                ) : (
                  <>
                    <span>Access Dashboard</span>
                    <ChevronRight size={18} />
                  </>
                )}
              </button>
            </form>

            <div className="mt-6 pt-5 border-t border-border text-center text-[11px] text-muted flex items-center justify-center gap-1.5">
              <Shield className="w-3.5 h-3.5 text-primary shrink-0" />
              <span>Protected by httpOnly session cookies & server-side revocation</span>
            </div>
          </div>
        </div>
      </div>

      {/* Footer */}
      <footer className="relative z-10 px-4 sm:px-6 py-5 border-t border-border bg-background/80 backdrop-blur-md">
        <div className="max-w-7xl mx-auto flex flex-col sm:flex-row items-center justify-between gap-3 text-xs font-medium text-muted">
          <div className="flex flex-col sm:flex-row items-center gap-2 sm:gap-5">
            <span>© {new Date().getFullYear()} AKA Innovations</span>
            <div className="flex items-center gap-1.5 sm:border-l sm:pl-5 border-border">
              <Shield className="w-3.5 h-3.5 text-primary" />
              <span>Human-Approved Outreach Gate Enabled</span>
            </div>
          </div>
          <span className="text-[11px] uppercase tracking-widest font-bold text-primary/80">
            Growth Engine v1
          </span>
        </div>
      </footer>
    </div>
  );
}
