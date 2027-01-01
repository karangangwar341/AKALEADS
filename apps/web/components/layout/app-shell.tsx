"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  Briefcase,
  CheckSquare,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Globe,
  Inbox,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Menu,
  Moon,
  Plug,
  Search,
  Sun,
  User,
  Users,
  X,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { apiFetch, clearAuth, getStoredUser, subscribeApiLoading, type AuthUser } from "@/lib/api";
import { NextCycleTimer } from "@/components/layout/next-cycle-timer";

const NAV_GROUPS = [
  {
    label: "Core",
    items: [
      { href: "/overview", label: "Overview", icon: LayoutDashboard },
      { href: "/leads", label: "Prospects", icon: Users },
      { href: "/discovery", label: "Discovery", icon: Search },
      { href: "/audits", label: "Website Auditor", icon: Globe },
    ],
  },
  {
    label: "Growth",
    items: [
      { href: "/campaigns", label: "Campaigns", icon: Megaphone },
      { href: "/approvals", label: "Approvals", icon: CheckSquare },
      { href: "/inbox", label: "Inbox", icon: Inbox },
      { href: "/crm", label: "CRM", icon: Briefcase },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { href: "/agents", label: "AI Studio", icon: Bot },
      { href: "/analytics", label: "Analytics", icon: BarChart3 },
      { href: "/settings", label: "Integrations", icon: Plug },
      { href: "/monitor", label: "System Monitor", icon: Activity },
    ],
  },
];

const ALL_NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [ready, setReady] = useState(false);
  const [slowBoot, setSlowBoot] = useState(false);
  const [apiBusy, setApiBusy] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const profileRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMobileOpen(false);
        setProfileOpen(false);
      }
    };
    const onDown = (e: MouseEvent) => {
      if (profileRef.current && !profileRef.current.contains(e.target as Node)) {
        setProfileOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, []);

  useEffect(() => {
    return subscribeApiLoading((count) => setApiBusy(count > 0));
  }, []);

  useEffect(() => {
    let active = true;
    const slowTimer = window.setTimeout(() => {
      if (active) setSlowBoot(true);
    }, 2500);
    const cached = getStoredUser();
    if (cached) setUser(cached);
    apiFetch<AuthUser>("/users/me")
      .then((me) => {
        if (!active) return;
        setUser(me);
        setReady(true);
      })
      .catch(() => {
        if (!active) return;
        clearAuth();
        router.replace("/login");
      })
      .finally(() => {
        window.clearTimeout(slowTimer);
      });
    const savedTheme = localStorage.getItem("aka_ge_theme") || localStorage.getItem("theme");
    const systemPrefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    if (savedTheme === "dark" || (!savedTheme && systemPrefersDark)) {
      setTheme("dark");
      document.documentElement.classList.add("dark-theme");
    } else {
      setTheme("light");
      document.documentElement.classList.remove("dark-theme");
    }
    return () => {
      active = false;
      window.clearTimeout(slowTimer);
    };
  }, [router]);

  const toggleTheme = () => {
    if (theme === "light") {
      setTheme("dark");
      document.documentElement.classList.add("dark-theme");
      localStorage.setItem("aka_ge_theme", "dark");
    } else {
      setTheme("light");
      document.documentElement.classList.remove("dark-theme");
      localStorage.setItem("aka_ge_theme", "light");
    }
  };

  const handleLogout = async () => {
    await apiFetch("/auth/logout", { method: "POST" }).catch(() => {});
    queryClient.clear();
    clearAuth();
    router.replace("/login");
  };

  const activeItem = ALL_NAV_ITEMS.find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`)
  );

  if (!ready) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-dashboard-mesh">
        <div className="flex flex-col items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center">
            <div className="w-5 h-5 rounded-full border-2 border-primary border-t-transparent animate-spin" />
          </div>
          <p className="text-xs font-bold uppercase tracking-widest text-muted">
            Loading AKA Growth Engine...
          </p>
          {slowBoot && (
            <p className="text-[11px] text-slate-500 max-w-xs text-center">
              Waking up the API server — first load after idle can take ~30 seconds.
            </p>
          )}
        </div>
      </div>
    );
  }

  const renderSidebarContent = (isCollapsed: boolean, onNavigate?: () => void) => {
    const showLabels = !isCollapsed;

    return (
      <aside
        className="flex flex-col h-full w-full relative overflow-hidden text-white lg:border-r border-white/5"
        style={{
          background: "linear-gradient(180deg, #0f172a 0%, #0b1220 50%, #020617 100%)",
        }}
      >
        {/* Top Ambient Emerald Glow */}
        <div className="absolute top-0 left-0 w-full h-64 bg-primary/10 blur-2xl opacity-40 pointer-events-none" />

        {/* Brand */}
        <div
          className={`flex items-center relative z-10 ${
            isCollapsed ? "justify-center px-0 py-6" : "gap-3 px-5 py-5"
          }`}
        >
          <img
            src="/logo.svg"
            alt="AKA Innovations"
            width={36}
            height={36}
            className="w-9 h-9 object-contain shrink-0 transition hover:scale-105"
          />

          {showLabels && (
            <div className="flex-1 min-w-0">
              <div className="text-white font-bold text-base leading-tight tracking-tight truncate">
                AKA Engine
              </div>
              <div className="text-[9px] text-white/50 uppercase tracking-[0.28em] font-bold mt-0.5 truncate">
                Growth Platform
              </div>
            </div>
          )}

          {onNavigate && (
            <button
              type="button"
              onClick={onNavigate}
              className="lg:hidden p-1.5 rounded-xl bg-white/5 text-white/50 hover:text-white transition-colors"
              aria-label="Close menu"
            >
              <X size={16} />
            </button>
          )}
        </div>

        {/* Navigation */}
        <nav className={`flex-1 relative z-10 overflow-y-auto no-scrollbar ${isCollapsed ? "px-2" : "px-3"}`}>
          {NAV_GROUPS.map((group, gIdx) => (
            <div key={group.label} className={gIdx > 0 ? "mt-4" : ""}>
              {showLabels && (
                <p className="px-4 text-[11px] uppercase tracking-[0.18em] font-bold text-white/60 mb-2">
                  {group.label}
                </p>
              )}
              {group.items.map(({ href, label, icon: Icon }) => {
                const active = pathname === href || pathname.startsWith(`${href}/`);
                return (
                  <Link
                    key={href}
                    href={href}
                    onClick={onNavigate}
                    title={isCollapsed ? label : undefined}
                    className={`flex items-center rounded-xl text-sm transition-all duration-300 group relative ${
                      isCollapsed
                        ? "justify-center gap-0 px-0 py-2 mx-auto w-11 mb-1"
                        : "gap-3 px-3 py-2 mb-1"
                    } ${
                      active
                        ? "bg-white/10 text-white shadow-inner"
                        : "text-white/55 hover:text-white hover:bg-white/5"
                    }`}
                  >
                    <div
                      className={`w-9 h-9 rounded-xl flex items-center justify-center transition shrink-0 ${
                        active
                          ? "bg-primary/20 text-primary"
                          : "bg-white/5 text-white/35 group-hover:text-white group-hover:bg-white/10"
                      }`}
                    >
                      <Icon size={17} />
                    </div>

                    {showLabels && (
                      <div className="flex-1 min-w-0">
                        <div className="font-semibold tracking-tight truncate">{label}</div>
                      </div>
                    )}

                    {active && showLabels && (
                      <>
                        <ChevronRight size={13} className="text-primary opacity-80 shrink-0" />
                        <div className="absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-5 bg-primary rounded-r-full shadow-md shadow-primary/50" />
                      </>
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Footer */}
        <div
          className={`space-y-2 border-t border-white/5 bg-black/30 backdrop-blur z-10 ${
            isCollapsed ? "p-2.5" : "p-4"
          }`}
        >
          <a
            href={
              process.env.NEXT_PUBLIC_CMS_URL ||
              (process.env.NODE_ENV === "production"
                ? "https://akainnovations.com/admin"
                : "http://localhost:3001/admin")
            }
            target="_blank"
            rel="noopener noreferrer"
            title={isCollapsed ? "Website CMS Portal" : undefined}
            className={`flex items-center justify-center gap-2 text-emerald-400 hover:text-emerald-300 text-xs font-bold tracking-wider uppercase w-full rounded-xl transition bg-emerald-500/10 hover:bg-emerald-500/20 ${
              showLabels ? "py-2.5 px-3" : "py-3"
            }`}
          >
            <ExternalLink size={14} />
            {showLabels && <span>Website CMS</span>}
          </a>
          <button
            type="button"
            onClick={handleLogout}
            className={`flex items-center justify-center gap-2.5 text-white/75 hover:text-rose-300 text-xs font-bold tracking-widest uppercase w-full rounded-xl transition hover:bg-rose-500/10 min-h-[40px] ${
              showLabels ? "py-2.5" : "py-3"
            }`}
          >
            <LogOut size={16} aria-hidden="true" />
            {showLabels && <span>Logout</span>}
          </button>
        </div>
      </aside>
    );
  };

  return (
    <div className="min-h-screen h-screen flex bg-dashboard-mesh relative overflow-hidden">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[200] focus:rounded-xl focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-bold focus:text-white focus:shadow-lg"
      >
        Skip to main content
      </a>
      {/* Global in-flight API progress bar */}
      {apiBusy && (
        <div
          role="status"
          aria-live="polite"
          aria-label="Syncing with server"
          className="fixed top-0 left-0 right-0 z-[100] h-0.5 bg-emerald-500/20 overflow-hidden pointer-events-none"
        >
          <div className="h-full w-1/3 bg-emerald-500 animate-[pulse_1s_ease-in-out_infinite] rounded-full mx-auto" />
        </div>
      )}
      {apiBusy && (
        <div className="fixed bottom-4 right-4 z-[100] inline-flex items-center gap-2 rounded-full bg-slate-900/90 text-white px-3 py-1.5 text-[11px] font-medium shadow-lg pointer-events-none">
          <span className="h-3 w-3 rounded-full border-2 border-emerald-400 border-t-transparent animate-spin" />
          Syncing…
        </div>
      )}
      {/* Desktop Collapsible Sidebar */}
      <div
        className={`hidden lg:flex relative shrink-0 h-full overflow-visible transition-all duration-300 z-[60] ${
          collapsed ? "w-16" : "w-60"
        }`}
      >
        {renderSidebarContent(collapsed)}

        <button
          type="button"
          onClick={() => setCollapsed((current) => !current)}
          className="hidden lg:flex absolute -right-3 top-20 w-6 h-6 items-center justify-center rounded-full bg-card border border-border text-foreground shadow-sm z-[70] hover:border-primary/40 hover:text-primary transition-colors"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          {collapsed ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}
        </button>
      </div>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div
          className="lg:hidden fixed inset-0 z-50 flex"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation menu"
        >
          <div
            className="absolute inset-0 bg-slate-900/60 backdrop-blur-sm"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 h-full w-[272px] shadow-2xl overflow-hidden">
            {renderSidebarContent(false, () => setMobileOpen(false))}
          </div>
        </div>
      )}

      {/* Right Column: Sticky Topbar + Scrollable Main */}
      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-hidden">
        <header className="h-16 flex items-center justify-between px-4 sm:px-6 lg:px-8 shrink-0 sticky top-0 z-40 bg-background/80 backdrop-blur-md border-b border-border">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden inline-flex items-center justify-center h-10 w-10 rounded-xl border border-border bg-card text-foreground shadow-sm hover:border-primary/30 hover:text-primary transition-colors"
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>

            <div className="hidden sm:flex items-center gap-2.5 min-w-0">
              <span className="text-[10px] font-bold uppercase tracking-widest text-muted/70">
                Workspace
              </span>
              <ChevronRight size={13} className="text-muted/40" />
              <span className="text-xs font-bold uppercase tracking-widest text-primary truncate">
                {activeItem?.label || "Overview"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 sm:gap-3 ml-auto">
            <NextCycleTimer />

            <Link
              href="/approvals"
              className="relative p-2.5 min-h-[40px] min-w-[40px] inline-flex items-center justify-center rounded-xl text-muted hover:bg-primary/10 hover:text-primary transition-colors group"
              title="Approval Center"
              aria-label="Approval Center"
            >
              <Bell size={19} aria-hidden="true" />
            </Link>

            <button
              type="button"
              onClick={toggleTheme}
              className="p-2.5 min-h-[40px] min-w-[40px] inline-flex items-center justify-center rounded-xl text-muted hover:bg-primary/10 hover:text-primary transition-colors group"
              title={theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
              aria-label={theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
            >
              {theme === "light" ? (
                <Moon size={19} aria-hidden="true" />
              ) : (
                <Sun size={19} aria-hidden="true" />
              )}
            </button>

            <div className="h-6 w-px bg-border mx-1" />

            {/* Accessible User Profile Dropdown */}
            <div className="relative" ref={profileRef}>
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={profileOpen}
                onClick={() => setProfileOpen((v) => !v)}
                className="flex items-center gap-3 cursor-pointer p-1.5 pr-3 rounded-2xl bg-primary/5 hover:bg-primary/10 border border-primary/10 hover:border-primary/20 transition-colors focus:outline-none focus:ring-2 focus:ring-primary/40"
              >
                <div className="relative">
                  <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-primary to-primary-hover flex items-center justify-center font-bold text-white shadow-md text-sm">
                    {user?.full_name ? user.full_name.charAt(0).toUpperCase() : <User size={16} aria-hidden="true" />}
                  </div>
                  <span className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 bg-emerald-500 border-2 border-background rounded-full z-10" aria-hidden="true" />
                </div>

                <div className="text-left hidden sm:flex flex-col justify-center min-w-[4.5rem]">
                  <p className="text-sm font-bold text-foreground leading-none mb-1 truncate max-w-[140px]">
                    {user?.full_name || "Operator"}
                  </p>
                  <div className="flex items-center">
                    <span className="text-[11px] font-bold uppercase tracking-wide text-primary px-1.5 py-0.5 rounded-md bg-primary/10 border border-primary/20">
                      {user?.role || "owner"}
                    </span>
                  </div>
                </div>

                <ChevronDown
                  size={15}
                  aria-hidden="true"
                  className={`text-muted transition-transform ${profileOpen ? "rotate-180" : ""}`}
                />
              </button>

              {profileOpen && (
                <div
                  role="menu"
                  className="absolute top-full right-0 mt-2 w-48 py-2 bg-card border border-border rounded-2xl shadow-modal z-50"
                >
                  <Link
                    role="menuitem"
                    href="/settings"
                    onClick={() => setProfileOpen(false)}
                    className="w-full flex items-center gap-3 px-4 py-2.5 text-sm font-medium text-foreground hover:bg-primary/5 hover:text-primary transition-colors"
                  >
                    <Plug size={15} className="text-muted" aria-hidden="true" />
                    <span>Integrations</span>
                  </Link>
                  <button
                    role="menuitem"
                    type="button"
                    className="w-full flex items-center gap-3 px-4 py-2.5 text-sm font-medium text-rose-600 hover:bg-rose-500/10 transition-colors"
                    onClick={handleLogout}
                  >
                    <LogOut size={15} aria-hidden="true" />
                    <span>Sign out</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <main id="main-content" className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8">
          <div className="max-w-[1440px] w-full mx-auto">{children}</div>
        </main>
      </div>
    </div>
  );
}
