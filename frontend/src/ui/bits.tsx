import { createContext, ReactNode, useContext, useEffect, useRef, useState } from "react";
import { A } from "../router";
import { ApiError, api, callText, day, Game, League, pct, Player, Pred, Spec, StatDef, Team, time } from "../api";
import { snapshot } from "../snapshot";

export interface AppState { leagues: League[]; league: League; setLeague: (id: string) => void; today: string; ai: boolean; saved: Set<number>; toggleSave: (p: Pred) => void; openPred: (id: number) => void; openProp: (p: { id: string; book?: string; side?: string }) => void; reload: () => void; toast: (m: string) => void }
export const AppCtx = createContext<AppState>(null as any);
export const useApp = () => useContext(AppCtx);
export const statOf = (s: Spec, k: string): StatDef | undefined => s.stats.find((x) => x.key === k);

const ini = (n: string) => n.split(" ").map((x) => x[0]).slice(0, 2).join("");
export function Img({ src, name, size = 32, round }: { src?: string | null; name: string; size?: number; round?: boolean }) {
  const [bad, set] = useState(false);
  useEffect(() => set(false), [src]);
  const st = { width: size, height: size, fontSize: size * 0.36 };
  return src && !bad && !snapshot ? <img className={"img" + (round ? " round" : "")} style={st} src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => set(true)} /> : <span className={"img ph" + (round ? " round" : "")} style={st} aria-hidden="true">{ini(name)}</span>;
}
/** Team mark. Logos load from the league's media host when reachable; otherwise a colour chip with the abbreviation. */
export function Mark({ t, size = 26 }: { t: Team; size?: number }) {
  const [bad, set] = useState(false);
  if (t?.logo && !bad && !snapshot) return <img className="img" style={{ width: size, height: size }} src={t.logo} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => set(true)} />;
  return <span className="chipteam" style={{ width: size, height: size, borderColor: t?.color ?? undefined, fontSize: size * (t?.abbr.length > 3 ? 0.28 : 0.36) }} aria-hidden="true">{t?.abbr.slice(0, 4)}</span>;
}
export const PlayerLink = ({ p, children }: { p: Player; children?: ReactNode }) => <A to={`/player/${p.id}`} className="plink">{children ?? p.name}</A>;

export const Loading = ({ rows = 5 }: { rows?: number }) => <div className="skel" aria-busy="true" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <i key={i} />)}</div>;
export function Failed({ e, retry }: { e: ApiError; retry?: () => void }) {
  return <div className="note bad" role="alert"><p>{e.message}</p>{retry && !snapshot && <button className="btn" onClick={retry}>Try again</button>}</div>;
}
export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => <div className="empty"><h3>{title}</h3>{children && <div>{children}</div>}</div>;
export const Head = ({ title, sub, right }: { title: ReactNode; sub?: ReactNode; right?: ReactNode }) => <header className="phead"><div><h1>{title}</h1>{sub && <p>{sub}</p>}</div>{right}</header>;
export const Panel = ({ title, right, children, flush, id }: { title?: ReactNode; right?: ReactNode; children: ReactNode; flush?: boolean; id?: string }) => <section className={"panel" + (flush ? " flush" : "")} id={id}>{title && <div className="ptitle"><h2>{title}</h2>{right}</div>}{children}</section>;
export function Seg<T extends string>({ value, onChange, options, label }: { value: T; onChange: (v: T) => void; options: [T, string][]; label: string }) {
  return <div className="seg" role="group" aria-label={label}>{options.map(([k, l]) => <button key={k} aria-pressed={k === value} onClick={() => onChange(k)}>{l}</button>)}</div>;
}
export const Select = ({ label, value, onChange, children }: { label: string; value: string | number; onChange: (v: string) => void; children: ReactNode }) => <label className="field"><span>{label}</span><select value={value} onChange={(e) => onChange(e.target.value)}>{children}</select></label>;

export const tier = (c: number) => (c >= 75 ? "High" : c >= 55 ? "Medium" : "Low");
export function Confidence({ v }: { v: number }) {
  return <span className="conf" title={`Confidence ${v} out of 100`}><span className="cbar" aria-hidden="true">{[20, 40, 60, 80, 95].map((t) => <i key={t} className={v >= t - 10 ? "on" : ""} />)}</span><b>{v}</b><small>{tier(v)}</small></span>;
}
export const Status = ({ s }: { s: string }) => {
  const m: Record<string, [string, string]> = { out: ["bad", "Out"], doubtful: ["bad", "Doubtful"], questionable: ["warn", "Questionable"], probable: ["ok", "Probable"], hit: ["ok", "Hit"], miss: ["bad", "Miss"], void: ["mute", "Void"], pending: ["mute", "Pending"], awaiting: ["mute", "Awaiting result"], superseded: ["mute", "Superseded"], withdrawn: ["mute", "Withdrawn"], live: ["ok", "Connected"], partial: ["warn", "Partial"], missing: ["bad", "Not connected"], incomplete: ["bad", "Integration incomplete"], loading: ["warn", "Loading"], ok: ["ok", "Loaded"], unchanged: ["ok", "Up to date"], error: ["bad", "Failed"], unavailable: ["mute", "Not published"], unknown: ["mute", "Unknown"] };
  const [c, l] = m[s] ?? ["mute", s];
  return <span className={"st " + c}><svg viewBox="0 0 10 10" aria-hidden="true">{c === "ok" ? <path d="M1.500 5.500 4 8l4.500-6" /> : c === "bad" ? <path d="m2 2 6 6M8 2 2 8" /> : c === "warn" ? <path d="M5 1v5M5 8.400v.4" /> : <path d="M2 5h6" />}</svg>{l}</span>;
};

export function GameCard({ g, spec }: { g: Game; spec: Spec }) {
  const p = g.projection, done = g.status === "final" || g.status === "live";
  const side = (k: "away" | "home") => {
    const t = g[k], sc = g[`${k}_score` as const], o = g[k === "home" ? "away_score" : "home_score"];
    return <div className={"gside" + (g.status === "final" && (sc ?? 0) < (o ?? 0) ? " lost" : "")}><Mark t={t} /><span className="gname">{t?.name}</span>{done ? <b>{sc ?? "—"}</b> : p ? <span className="gproj">{p.teams[k][p.score_stat]?.toFixed(spec.id === "nba" ? 0 : 1)}</span> : null}</div>;
  };
  const fav = p ? (p.home_win >= 0.5 ? g.home : g.away) : null;
  return (
    <A to={`/game/${g.id}`} className="gcard">
      <div className="gtop"><span>{g.status === "final" ? g.status_detail || "Final" : g.status === "live" ? <b className="livedot">{g.status_detail || "Live"}</b> : g.status === "awaiting" ? "Awaiting result" : g.status === "postponed" ? "Postponed" : time(g.start_time)}</span><span>{!done && p ? "Projected" : g.meta?.tv ?? ""}</span></div>
      {side("away")}{side("home")}
      {p && !done && fav && <div className="gfoot">{fav.abbr} {pct(Math.max(p.home_win, 1 - p.home_win))} to win</div>}
    </A>
  );
}
export const GameGrid = ({ games, spec }: { games: Game[]; spec: Spec }) => <div className="ggrid">{games.map((g) => <GameCard key={g.id} g={g} spec={spec} />)}</div>;

export function PredCard({ p, showLeague }: { p: Pred; showLeague?: boolean }) {
  const { openPred, saved, toggleSave, leagues } = useApp();
  const lg = leagues.find((l) => l.id === p.league_id), w = (lg?.spec?.windows ?? [5, 10]).filter((x) => x === 5 || x === 10);
  const on = saved.has(p.id), f = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(p.decimals));
  const hit = p.hits.l10 ?? p.hits.l5, k = hit ? (p.side === "over" ? hit[0] : hit[1] - hit[0]) : 0;
  return (
    <article className="pcard">
      <div className="pwho">
        <Img src={p.player.headshot} name={p.player.name} size={44} round />
        <div><PlayerLink p={p.player} /><p>{showLeague && lg?.name + " · "}{p.team.abbr} {p.is_home ? "vs" : "at"} <A to={`/game/${p.game_id}`}>{p.opponent.abbr}</A> · {day(p.game_start, { weekday: "short" })} {time(p.game_start)}</p></div>
      </div>
      <div className="pcall"><span>{p.market_label}</span><b>{callText(p)}</b></div>
      <dl className="pstats">
        <div><dt>Projected</dt><dd className="hi">{f(p.projection)}</dd></div>
        <div><dt>Season</dt><dd>{f(p.averages.season)}</dd></div>
        {w.map((x) => <div key={x}><dt>Last {x}</dt><dd>{f(p.averages["l" + x])}</dd></div>)}
        <div><dt>Opp. allows</dt><dd>{p.opp.rank ? <>{ord(p.opp.rank)} <small>most of {p.opp.of}</small></> : "—"}</dd></div>
      </dl>
      <div className="pprob"><b>{pct(p.probability)}</b><span>probability</span></div>
      <div className="pconf"><Confidence v={p.confidence} /><span>confidence</span></div>
      <div className="psup">
        <p><b>For</b> {hit && k * 2 >= hit[1] ? `Happened in ${k} of the last ${hit[1]} games. ` : ""}{p.lean != null ? `${Math.round(p.lean * 100)} points likelier than in a normal game.` : p.season_hits ? `Reached in ${p.season_hits[0]} of ${p.season_hits[1]} games this season.` : ""}</p>
        <p><b>Risk</b> {hit && k * 2 < hit[1] ? `Happened in only ${k} of the last ${hit[1]} games. ` : ""}{p.risks[0]}</p>
      </div>
      <div className="pact">
        <button className="btn why" onClick={() => openPred(p.id)}>Why this prediction?</button>
        <button className={"btn icon" + (on ? " on" : "")} aria-pressed={on} aria-label={on ? `Remove ${p.headline} from saved` : `Save ${p.headline}`} onClick={() => toggleSave(p)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2h8v12l-4-3-4 3z" /></svg></button>
      </div>
    </article>
  );
}
export const ord = (n: number) => n + (n % 100 > 10 && n % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th");

export interface Col<T> { key: string; head: ReactNode; cell: (r: T) => ReactNode; sort?: (r: T) => number | string | null; num?: boolean; title?: string }
export function Table<T>({ cols, rows, id, initial, max }: { cols: Col<T>[]; rows: T[]; id: (r: T, i: number) => string | number; initial?: [string, 1 | -1]; max?: number }) {
  const [s, set] = useState<[string, 1 | -1] | undefined>(initial);
  const [all, setAll] = useState(false);
  const c = s && cols.find((x) => x.key === s[0]);
  const v = c?.sort ? [...rows].sort((a, b) => { const x = c.sort!(a), y = c.sort!(b); return x == null ? 1 : y == null ? -1 : (x < y ? -1 : x > y ? 1 : 0) * s![1]; }) : rows;
  const show = max && !all ? v.slice(0, max) : v;
  return (
    <>
      <div className="tw" tabIndex={0} role="region" aria-label="Scrollable table"><table>
        <thead><tr>{cols.map((c) => <th key={c.key} className={c.num ? "n" : ""} title={c.title} aria-sort={s?.[0] === c.key ? (s[1] === 1 ? "ascending" : "descending") : undefined}>{c.sort ? <button onClick={() => set([c.key, s?.[0] === c.key ? (-s[1] as 1 | -1) : c.num ? -1 : 1])}>{c.head}<i>{s?.[0] === c.key ? (s[1] === 1 ? "▲" : "▼") : ""}</i></button> : c.head}</th>)}</tr></thead>
        <tbody>{show.map((r, i) => <tr key={id(r, i)}>{cols.map((c) => <td key={c.key} className={c.num ? "n" : ""}>{c.cell(r)}</td>)}</tr>)}</tbody>
      </table></div>
      {max && rows.length > max && <button className="btn wide" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length}`}</button>}
    </>
  );
}

export function Dialog({ open, onClose, children, label }: { open: boolean; onClose: () => void; children: ReactNode; label: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
    document.body.style.overflow = open ? "hidden" : "";
    return () => { document.body.style.overflow = ""; };
  }, [open]);
  return <dialog ref={ref} className="drawer" aria-label={label} onClose={onClose} onClick={(e) => e.target === ref.current && onClose()}>{open && children}</dialog>;
}
export function useSaved(toast: (m: string) => void): [Set<number>, (p: Pred) => void] {
  const [s, set] = useState<Set<number>>(new Set());
  useEffect(() => { api<Pred[]>("/saved").then((r) => set(new Set(r.map((p) => p.id)))).catch(() => {}); }, []);
  return [s, async (p) => {
    const on = s.has(p.id), flip = (add: boolean) => set((o) => { const n = new Set(o); add ? n.add(p.id) : n.delete(p.id); return n; });
    flip(!on);
    try { await api(`/saved/${p.id}`, { method: on ? "DELETE" : "PUT" }); toast(on ? "Removed from saved" : "Saved"); } catch (e) { flip(on); toast((e as Error).message); }
  }];
}
