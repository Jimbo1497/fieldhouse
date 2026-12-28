import { useCallback, useEffect, useRef, useState } from "react";
import { snapshot, resolveSnapshot } from "./snapshot";

export interface StatDef { key: string; label: string; short: string; group: string; decimals: number; percent: boolean; higher_better: boolean; agg: string; note?: string | null }
export interface MarketDef { key: string; label: string; unit: string; exposure: string; min_average: number; positions: string[] | null; milestones: number[]; calls: boolean }
export interface Spec {
  id: string; sport: string; name: string; season_spans: boolean; exposure: string; exposure_label: string; windows: number[]; stats: StatDef[]; team_stats: StatDef[];
  markets: MarketDef[]; capabilities: { name: string; status: "live" | "partial" | "missing"; detail: string }[]; headline: string[]; team_headline: string[]; model_note: string; min_games: number;
}
export interface League {
  id: string; sport: string; name: string; kind: string; enabled: boolean; source: string | null; spec: Spec | null; error?: string; status: "live" | "partial" | "loading" | "incomplete";
  rows: number; job: { step: string; note?: string } | null; last_updated: string | null; data_through: string | null; problems: string[];
}
export interface Team { id: string; abbr: string; name: string; color: string | null; logo: string | null }
export interface Player { id: string; name: string; position: string | null; headshot: string | null; jersey: string | null; team_id: string | null }
export interface Game {
  id: string; league_id: string; season: number; week: number | null; start_time: string | null; game_date: string; home: Team; away: Team; home_id: string; away_id: string; home_score: number | null; away_score: number | null;
  status: "scheduled" | "live" | "final" | "postponed" | "awaiting"; status_detail: string | null; venue: string | null; meta: any;
  projection?: { teams: Record<"home" | "away", Record<string, number>>; margin: number; home_win: number; score_stat: string; margin_sd: number; track_record: any } | null;
  skipped?: { player_id: string; name: string; reason: string; team_id: string }[]; freshness?: any;
}
export interface Pred {
  id: number; league_id: string; game_id: string; market: string; market_label: string; unit: string; decimals: number; kind: "edge" | "floor"; side: "over" | "under"; line: number; projection: number; probability: number; confidence: number;
  game_start: string; created_at: string; player: Player; team: Team; opponent: Team; averages: Record<string, number | null>; opp: any; hits: Record<string, [number, number]>; season_hits: [number, number] | null; lean: number | null; expected_exposure: any;
  is_home: boolean; status: "pending" | "awaiting" | "settled" | "superseded" | "withdrawn"; outcome: { result: "hit" | "miss" | "void"; actual: number | null; note: string | null } | null; event: { event: string; reason: string } | null; headline: string; need: string; risks: string[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: any) { super(message); }
}
const cid = (() => {
  try {
    let v = localStorage.getItem("fh-client");
    if (!v) localStorage.setItem("fh-client", (v = crypto.randomUUID()));
    return v;
  } catch { return "anonymous-session-00000000"; }
})();
let token = "";
try { token = sessionStorage.getItem("fh-admin") ?? ""; } catch { /* storage blocked */ }
export const admin = {
  get token() { return token; },
  set(v: string) { token = v; try { v ? sessionStorage.setItem("fh-admin", v) : sessionStorage.removeItem("fh-admin"); } catch { /* storage blocked */ } },
};

export async function api<T = any>(path: string, opt: { method?: string; body?: any } = {}): Promise<T> {
  if (snapshot) return resolveSnapshot(path, opt.method ?? "GET") as T;
  let r: Response;
  try {
    r = await fetch("/api" + path, {
      method: opt.method ?? "GET",
      headers: { "X-Client-Id": cid, ...(token ? { "X-Admin-Token": token } : {}), ...(opt.body ? { "Content-Type": "application/json" } : {}) },
      body: opt.body ? JSON.stringify(opt.body) : undefined,
    });
  } catch { throw new ApiError(0, "The server cannot be reached. Check that it is running, then try again."); }
  if (r.status === 401 && !path.startsWith("/admin")) { location.reload(); return new Promise<T>(() => {}); } // the sign-in ran out: the server answers with its sign-in page
  if (r.status === 204) return undefined as T;
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new ApiError(r.status, typeof j?.detail === "string" ? j.detail : "The request was not accepted.", j?.detail);
  return j as T;
}

/** Fetch with stale-while-refresh and optional polling. */
export function useApi<T = any>(path: string | null, every = 0) {
  const [s, set] = useState<{ data?: T; error?: ApiError; loading: boolean; path: string | null }>({ loading: !!path, path });
  const live = useRef(0);
  const load = useCallback(async () => {
    if (!path) return;
    const n = ++live.current;
    try {
      const data = await api<T>(path);
      if (n === live.current) set({ data, loading: false, path });
    } catch (e) {
      if (n === live.current) set((o) => ({ data: o.path === path ? o.data : undefined, error: e as ApiError, loading: false, path }));
    }
  }, [path]);
  useEffect(() => {
    set((o) => ({ ...o, error: undefined, loading: !!path }));
    load();
    if (!every || snapshot) return () => { live.current++; };
    const t = setInterval(() => document.visibilityState === "visible" && load(), every * 1000);
    return () => { live.current++; clearInterval(t); };
  }, [load, every, path]);
  return { ...s, data: s.data, reload: load };
}

const qs = (o: Record<string, any>) => { const p = new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null).map(([k, v]) => [k, String(v)])).toString(); return p ? "?" + p : ""; };
export { qs };

// ---- formatting
export const TZ = { current: undefined as string | undefined };
export function fmt(v: number | null | undefined, d?: Pick<StatDef, "decimals" | "percent">) {
  if (v == null) return "—";
  const t = d?.percent ? (v * 100).toFixed(1) + "%" : v.toFixed(d?.decimals ?? 1);
  return /^-[0.]+%?$/.test(t) ? t.slice(1) : t.replace("-", "−");
}
/** One game's value: counts show without decimals. */
export const fmt1 = (v: number | null | undefined, d?: Pick<StatDef, "decimals" | "percent">) => (v != null && !d?.percent && Number.isInteger(v) ? String(v).replace("-", "−") : fmt(v, d));
export const pct = (v: number | null | undefined, d = 0) => (v == null ? "—" : (v * 100).toFixed(d) + "%");
export const time = (s: string | null) => (s ? new Date(s).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "Time not set");
export const day = (s: string, o: Intl.DateTimeFormatOptions = { weekday: "short", month: "short", day: "numeric" }) => new Date(s.length === 10 ? s + "T12:00:00" : s).toLocaleDateString([], o);
export function ago(s: string | null | undefined) {
  if (!s) return "never";
  const m = Math.round((Date.now() - +new Date(s)) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : day(s);
}
export const seasonName = (y: number, sp?: Spec | null) => (sp?.season_spans ? `${y - 1}-${String(y).slice(2)}` : String(y));
export const callText = (p: Pred) => (p.kind === "floor" ? `${p.line + 0.5}+` : `${p.side === "over" ? "Over" : "Under"} ${p.line}`);
