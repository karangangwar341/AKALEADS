export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

const TOKEN_KEY = "aka_ge_token";
const USER_KEY = "aka_ge_user";

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
}

function isCookieOnlyProd(): boolean {
  if (typeof window === "undefined") return false;
  const h = window.location.hostname;
  return h !== "localhost" && h !== "127.0.0.1";
}

export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined" || isCookieOnlyProd()) return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): AuthUser | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AuthUser;
  } catch {
    return null;
  }
}

export function setAuth(token: string, user: AuthUser): void {
  if (typeof window === "undefined") return;
  // On akainnovations.com, rely exclusively on the httpOnly; Secure; SameSite=Lax cookie
  // (never store the raw JWT in localStorage where XSS could read it).
  if (isCookieOnlyProd()) {
    window.localStorage.removeItem(TOKEN_KEY);
  } else {
    window.localStorage.setItem(TOKEN_KEY, token);
  }
  window.localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export interface PaginationMeta {
  total?: number;
  limit?: number;
  offset?: number;
  has_more?: boolean;
  days?: number | null;
  request_id?: string;
}

type CacheEntry = { data: any; meta: PaginationMeta; timestamp: number };
const _getCache = new Map<string, CacheEntry>();
const _inFlightGets = new Map<string, Promise<{ data: any; meta: PaginationMeta }>>();
const DEFAULT_CACHE_TTL_MS = 60 * 1000; // 60s fresh window across page transitions
let _cacheEpoch = 0;

export function clearApiCache(): void {
  _cacheEpoch += 1;
  _getCache.clear();
  _inFlightGets.clear();
}

export function getCachedApiData<T = any>(path: string, maxAgeMs = 10 * 60 * 1000): T | undefined {
  const entry = _getCache.get(path);
  if (!entry) return undefined;
  if (Date.now() - entry.timestamp > maxAgeMs) {
    _getCache.delete(path);
    return undefined;
  }
  return entry.data as T;
}

export function clearAuth(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(USER_KEY);
  clearApiCache();
}

type LoadingListener = (activeCount: number) => void;
let _inFlightCount = 0;
const _loadingListeners = new Set<LoadingListener>();

function _notifyLoading(): void {
  _loadingListeners.forEach((fn) => fn(_inFlightCount));
}

export function subscribeApiLoading(listener: LoadingListener): () => void {
  _loadingListeners.add(listener);
  listener(_inFlightCount);
  return () => {
    _loadingListeners.delete(listener);
  };
}

export async function apiFetchWithMeta<T = any>(
  path: string,
  init: RequestInit = {}
): Promise<{ data: T; meta: PaginationMeta }> {
  const method = (init.method || "GET").toUpperCase();
  const isGet = method === "GET" && !init.body;
  const cacheKey = path;

  // Serve fresh cached GET responses instantly (0ms on page switches)
  if (isGet && init.cache !== "no-store") {
    const cached = _getCache.get(cacheKey);
    if (cached && Date.now() - cached.timestamp < DEFAULT_CACHE_TTL_MS) {
      return { data: cached.data as T, meta: cached.meta };
    }
    const existing = _inFlightGets.get(cacheKey);
    if (existing) {
      return existing as Promise<{ data: T; meta: PaginationMeta }>;
    }
  }

  const token = getToken();
  const headers = new Headers(init.headers || {});
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const reqEpoch = _cacheEpoch;
  const runner = (async () => {
    _inFlightCount += 1;
    _notifyLoading();
    try {
      const resp = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
      const json = await resp.json().catch(() => ({}));
      if (resp.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth/login")) {
        clearAuth();
        window.location.replace("/login");
        throw new Error("Session expired. Please sign in again.");
      }
      if (!resp.ok || json.success === false) {
        const msg = json?.error?.message || `Request failed (${resp.status})`;
        throw new Error(msg);
      }
      const meta: PaginationMeta = json?.meta && typeof json.meta === "object" ? json.meta : {};
      if (isGet) {
        if (reqEpoch === _cacheEpoch) {
          _getCache.set(cacheKey, { data: json.data, meta, timestamp: Date.now() });
        }
      } else {
        // Invalidate GET cache and advance epoch so stale in-flight GETs cannot repopulate cache or coalesce
        _cacheEpoch += 1;
        _getCache.clear();
        _inFlightGets.clear();
      }
      return { data: json.data as T, meta };
    } finally {
      _inFlightCount = Math.max(0, _inFlightCount - 1);
      _notifyLoading();
      if (isGet) {
        _inFlightGets.delete(cacheKey);
      }
    }
  })();

  if (isGet) {
    _inFlightGets.set(cacheKey, runner);
  }
  return runner;
}

export async function apiFetch<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await apiFetchWithMeta<T>(path, init);
  return res.data;
}

export function formatINR(value: number | null | undefined): string {
  const n = Number(value || 0);
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n);
}

const LABEL_OVERRIDES: Record<string, string> = {
  ai: "AI",
  seo: "SEO",
  crm: "CRM",
  ssl: "SSL",
  csv: "CSV",
  url: "URL",
  openstreetmap: "OpenStreetMap",
  local_ai: "Local AI",
  manual_csv: "Manual CSV",
  google_places: "Google Places",
};

export const INDUSTRY_SUGGESTIONS = [
  "education",
  "healthcare",
  "hospitality",
  "retail",
  "real_estate",
  "beauty_fitness",
  "professional_services",
  "manufacturing",
  "logistics",
  "general",
] as const;

export const CATEGORY_SUGGESTIONS = [
  "school",
  "preschool",
  "college",
  "coaching",
  "pharmacy",
  "dermatology",
  "dental",
  "plastic_surgery",
  "orthopedics",
  "ophthalmology",
  "cardiology",
  "restaurant",
  "cafe",
  "hotel",
  "salon",
  "gym",
  "real_estate",
  "interior_design",
  "supermarket",
  "jewellery",
  "electronics",
  "retail",
  "law_firm",
  "accounting",
  "logistics",
  "manufacturing",
] as const;

export function formatLabel(value: string | null | undefined): string {
  if (!value) return "—";
  const key = value.toLowerCase();
  if (LABEL_OVERRIDES[key]) return LABEL_OVERRIDES[key];
  return value
    .replace(/_/g, " ")
    .split(" ")
    .map((word) => {
      const lw = word.toLowerCase();
      if (LABEL_OVERRIDES[lw]) return LABEL_OVERRIDES[lw];
      return word.charAt(0).toUpperCase() + word.slice(1);
    })
    .join(" ");
}
