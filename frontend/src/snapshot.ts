import { savedOdds, type SavedOdds } from "./snapodds";
/** A saved copy of the app: the same interface reading data frozen in the page. Set only in the snapshot build. */
type Snap = { at: string; get: Record<string, any>; predictions: any[]; players: Record<string, any> };
/** Lists of alike objects are saved as one row of names and rows of values, which more than halves the size. */
function open(v: any): any {
  if (Array.isArray(v)) return v.map(open);
  if (!v || typeof v !== "object") return v;
  if (v["~k"]) return v["~r"].map((r: any[]) => Object.fromEntries(v["~k"].map((k: string, i: number) => [k, open(r[i])])));
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, open(x)]));
}
const json = (f: string) => fetch(f).then((r) => { if (!r.ok) throw Error("The saved data could not be loaded."); return r.json(); }).then(open);
/** scripts/snapshot.py adds this tag and writes core.json plus numbered files holding the detail pages. */
const parts = +(document.querySelector('meta[name="fieldhouse-parts"]')?.getAttribute("content") ?? 0);
export const snapshot: Snap | undefined = parts ? await json("core.json") : undefined;
let lines: Promise<SavedOdds & { byId: Map<string, any> }> | undefined; // large, so read when an odds page first opens
const odds = () => (lines ??= json("props.json").then((o) => ({ ...o, byId: new Map(o.props.map((x: any) => [x.id, x])) })).catch((e) => { lines = undefined; throw e; }));
const files = new Map<number, Promise<any>>();
function detail(path: string) {
  let h = 0;
  for (const c of path) h = (h * 31 + c.charCodeAt(0)) % 1000003;
  const n = h % parts;
  if (!files.has(n)) files.set(n, json(`d${n}.json`).catch((e) => { files.delete(n); throw e; }));
  return files.get(n)!.then((d) => d[path]);
}
const saved = new Set<number>((() => { try { return JSON.parse(localStorage.getItem("fh-saved") ?? "[]"); } catch { return []; } })());

export async function resolveSnapshot(path: string, method: string): Promise<any> {
  const s = snapshot!;
  const { ApiError } = await import("./api");
  const [p, q] = path.split("?");
  const a = Object.fromEntries(new URLSearchParams(q));
  if (p.startsWith("/saved")) {
    const id = +p.split("/")[2];
    if (method === "PUT") saved.add(id);
    if (method === "DELETE") saved.delete(id);
    if (id) { try { localStorage.setItem("fh-saved", JSON.stringify([...saved])); } catch { /* storage blocked */ } return; }
    return s.predictions.filter((x) => saved.has(x.id));
  }
  if (method !== "GET" || p.startsWith("/admin")) throw new ApiError(400, "This is a saved copy. Run the app itself to use this control.");
  if (path in s.get) return s.get[path];
  if (p === "/predictions") {
    const all = s.predictions.filter((x) => (!a.league || x.league_id === a.league) && (a.kind === "all" || x.kind === (a.kind ?? "edge")));
    const r = all.filter((x) => (!a.market || x.market === a.market) && (!a.game || x.game_id === a.game) && x.confidence >= +(a.min_confidence ?? 0));
    const k: Record<string, (x: any, y: any) => number> = {
      confidence: (x, y) => y.confidence - x.confidence || y.probability - x.probability, probability: (x, y) => y.probability - x.probability, lean: (x, y) => (y.lean ?? 0) - (x.lean ?? 0),
      start: (x, y) => +new Date(x.game_start) - +new Date(y.game_start) || y.confidence - x.confidence, market: (x, y) => x.market.localeCompare(y.market) || y.confidence - x.confidence,
    };
    r.sort(k[a.sort ?? "confidence"]);
    const o = +(a.offset ?? 0);
    const base = s.get[`/predictions:${a.league ?? ""}`] ?? { games: [], considered: 0, skipped: {} };
    const mk = new Map(all.map((x) => [x.league_id + x.market, { league: x.league_id, key: x.market, label: x.market_label }]));
    return { ...base, total: r.length, rows: r.slice(o, o + +(a.limit ?? 60)), markets: [...mk.values()], games: base.games.filter((g: any) => all.some((x) => x.game_id === g.id)) };
  }
  if (["/odds/tracking", "/odds/board", "/odds/opportunities", "/odds/moves"].includes(p)) return savedOdds(await odds(), p, a, s.at);
  if (p.startsWith("/odds/players/")) {
    const [o, d] = await Promise.all([odds(), detail(p)]);
    return d ? { ...d, rows: d.rows.map((x: any) => ({ ...o.byId.get(x.id), ...x })) } : { rows: [], now: s.at };
  }
  if (p.startsWith("/odds/props/")) {
    const [o, d] = await Promise.all([odds(), detail(p)]);
    if (d) return { ...o.byId.get(p.slice(12)), ...d };
  }
  if (p === "/odds/results") return { total: 0, rows: [] };
  if (p === "/history") {
    const r = s.predictions.filter((x) => (!a.league || x.league_id === a.league) && (!a.market || x.market === a.market) && (a.status === "all" || !a.status || a.status === "pending"));
    const o = +(a.offset ?? 0);
    return { total: r.length, rows: r.slice(o, o + +(a.limit ?? 50)) };
  }
  if (p === "/players") {
    const t = s.players[a.league];
    let r = t.rows as any[];
    if (a.q) r = r.filter((x) => a.q.toLowerCase().split(/\s+/).every((w: string) => x.name.toLowerCase().includes(w)));
    if (a.position) r = r.filter((x) => x.position === a.position);
    const key = a.sort || t.sort;
    r = [...r].sort((x, y) => (y.stats[key] ?? -1e9) - (x.stats[key] ?? -1e9));
    const o = +(a.offset ?? 0);
    return { total: r.length, sort: key, positions: t.positions, rows: r.slice(o, o + +(a.limit ?? 50)) };
  }
  const d = await detail(path).catch((e) => { throw new ApiError(0, e.message); });
  if (d) return d;
  throw new ApiError(404, "This page is not part of the saved copy. It is available when the app is running.");
}
