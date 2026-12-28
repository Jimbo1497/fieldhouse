import { ReactNode, useEffect, useRef, useState } from "react";
import { ago, day, pct, qs, time, useApi } from "../api";
import { A } from "../router";
import { snapshot } from "../snapshot";
import { Calibration, Drivers, GameBars } from "../ui/charts";
import { Col, Confidence, Empty, Failed, Head, Img, Loading, Panel, Seg, Select, Table, useApp } from "../ui/bits";
import { american, dec, usePrefs } from "../prefs";

// ---------------------------------------------------------------- shapes
export interface Quote {
  key: string; book: string; book_name: string; mark: string; kind: "sportsbook" | "pickem" | "exchange"; offshore: boolean; provider: string; provider_name: string; over_implied: number | null; under_implied: number | null; line: number; over: number | null; under: number | null; state: "live" | "stale" | "off"; fair_over: number | null; margin: number | null; market_over?: number | null;
  p_over?: number; p_under?: number; seen_at: string; book_updated_at: string | null; changed_at: string; open: { line: number; over: number | null; under: number | null; at: string | null; source: string }; line_moves: number; price_moves: number;
}
export interface Value {
  book: string; book_name: string; side: "over" | "under"; line: number; price: number; p_model: number; p_model_no_push: number; p_push: number; p_implied: number; p_market: number | null; market_books: number; one_sided: boolean; gap: number; cautious: number; say: number;
  ev: number | null; ev_cautious: number | null; held: string | null; qualifies: boolean; score: number; parts: any[]; confidence: number; confidence_parts: any[]; risks: string[]; seen_at: string;
}
export interface Prop {
  id: string; league: string; league_name: string; market: string; market_label: string; unit: string; start: string; date: string; game_id: string | null; matchup: string; home: string; away: string; is_home: boolean; player: any; team: any; opponent: any; injury: any;
  quotes: Quote[]; estimate: any; no_estimate: string | null; compare: any; value: Value | null;
}
export const signed = (v: number | null | undefined, d = 1) => (v == null ? "—" : ((v * 100 > 0 ? "+" : "") + (v * 100).toFixed(d) + "%").replace("-", "−"));
export const cap = (s: string) => s[0].toUpperCase() + s.slice(1);
export const one = (v: number | null | undefined) => (v == null ? "—" : Math.abs(v) < 3 ? v.toFixed(2) : v.toFixed(1));

/** Odds in the form the user chose. */
export function Odds({ v }: { v: number | null | undefined }) {
  const [p] = usePrefs();
  return <>{v == null ? "—" : p.format === "decimal" ? dec(v).toFixed(2) : american(v)}</>;
}
export function Age({ q, short }: { q: { state: string; seen_at: string }; short?: boolean }) {
  if (snapshot) return <span className="st mute" title="Saved copy: this was the line at that time">{day(q.seen_at, { month: "short", day: "numeric" })}, {time(q.seen_at)}</span>;
  const [c, l] = ({ live: ["ok", "Confirmed"], stale: ["warn", "Stale, seen"], off: ["mute", "Not offered, checked"] } as any)[q.state];
  return <span className={"st " + c} title={`${day(q.seen_at)}, ${time(q.seen_at)}`}>{short ? ({ live: "", stale: "Stale, ", off: "Taken down, " } as any)[q.state] : l + " "}{ago(q.seen_at)}</span>;
}

/** A sportsbook's name with a short badge. Badges are initials, not the companies' logos, which are their property. */
export const KIND: Record<string, [string, string]> = { pickem: ["Pick'em", "Pays by the whole entry, so there are no odds for one pick. Only its line is compared."], exchange: ["Exchange", "People trade with each other here. Odds include the exchange's fee."] };
export const BookMark = ({ b }: { b: { mark?: string; book?: string; name?: string } }) => <span className="bm" aria-hidden="true">{b.mark ?? "?"}</span>;
export function Book({ q, plain }: { q: Pick<Quote, "book_name" | "mark" | "kind" | "offshore">; plain?: boolean }) {
  return <span className="book"><BookMark b={q} /><span>{q.book_name}{!plain && KIND[q.kind] && <small title={KIND[q.kind][1]}>{KIND[q.kind][0]}</small>}{!plain && q.offshore && <small title="Not licensed by any US state">Offshore</small>}</span></span>;
}
/** Every player name leads to the profile, opened at the prop it stands next to. */
export const PName = ({ p, market }: { p: { id: string | null; name: string }; market?: string }) => (p.id ? <A to={`/player/${p.id}${market ? "/" + market : ""}`} className="plink">{p.name}</A> : <b title="Not matched to a player in the statistics">{p.name}</b>);

// ---------------------------------------------------------------- no feed yet
export const useOdds = () => useApi<any>("/odds/status", 60);
export function NotConnected({ s }: { s: any }) {
  return (
    <>
      <Empty title="No sportsbook feed is connected yet">
        <p>This page fills with real lines once a licensed odds feed has a key. Until then it stays empty, because lines are never estimated or made up.</p>
        <ul><li>Get a key from {s.providers.filter((p: any) => !p.keyless).map((p: any, i: number, a: any[]) => <span key={p.id}>{i > 0 && (i === a.length - 1 ? " or " : ", ")}<a href={p.signup} target="_blank" rel="noreferrer">{p.name}</a></span>)}. Settings lists what each costs and carries.</li><li>Paste it under Settings. It is encrypted on the server and never sent back to a browser.</li><li>Lines for the leagues you choose arrive within a minute or so.</li></ul>
        <A to="/settings" className="btn">Open Settings</A>
      </Empty>
      <Panel title="Why a feed is needed"><p className="dim">DraftKings, FanDuel, BetMGM, Caesars, theScore Bet (formerly ESPN BET), bet365, Fanatics, BetRivers and Hard Rock Bet do not offer an odds API that is open to the public, and scraping their websites would break their terms. Feeds such as these collect the lines and license them to apps.</p></Panel>
      <Responsible />
    </>);
}
export const Responsible = () => <p className="resp">For research only. Estimates are often wrong, and no result is guaranteed. Lines and prices differ by state, not every sportsbook operates everywhere, and legal age applies: check the price in the sportsbook before relying on it. If betting stops being fun, call or text 1-800-GAMBLER, free and confidential in the US.</p>;

export function Gate({ title, sub, right, children }: { title: string; sub: string; right?: ReactNode; children: (s: any) => ReactNode }) {
  const { data, error, reload } = useOdds();
  return <><Head title={title} sub={sub} right={data?.connected || data?.recorded_changes ? right : undefined} />{error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={6} /> : !data.connected && !data.recorded_changes ? <NotConnected s={data} /> : <>{!data.connected && <div className="note"><p>The odds feed is switched off or has no key, so nothing here is updating. <A to="/settings">Open Settings</A></p></div>}{data.connected && !data.sportsbooks && !snapshot && <div className="note"><p><b>Only Kalshi is connected.</b> Its market data is open to everyone. DraftKings, FanDuel, BetMGM and the other sportsbooks need a key for one of the feeds. <A to="/settings">See feeds and prices</A></p></div>}{children(data)}</>}</>;
}

// ---------------------------------------------------------------- filters
const BLANK = { sport: "", league: "", player: "", team: "", game: "", market: "", date: "", side: "", min_odds: "", max_odds: "" };
type Fl = typeof BLANK;
function useDelayed<T>(v: T, ms = 300) { const [d, set] = useState(v); useEffect(() => { const t = setTimeout(() => set(v), ms); return () => clearTimeout(t); }, [v, ms]); return d; }
/** Choices on a page survive a visit to a player's profile and back. */
const kept: Record<string, any> = {};
export function useKept<T>(k: string, init: T): [T, (v: T) => void] { const [v, set] = useState<T>(k in kept ? kept[k] : init); return [v, (x) => { kept[k] = x; set(x); }]; }
export function useFilters(page = "") {
  const { league } = useApp(), old = kept[page + ":f"], was = useRef(old?.for ?? league.id);
  const [f, set] = useState<Fl>(old?.f ?? { ...BLANK, league: league.id }), [n, setN] = useState<number>(old?.n ?? 30), [p] = usePrefs();
  useEffect(() => { if (page) kept[page + ":f"] = { f, n, for: league.id }; });
  useEffect(() => { if (was.current === league.id) return; was.current = league.id; set((o) => ({ ...o, league: league.id, sport: "", game: "", market: "", team: "" })); setN(30); }, [league.id]);
  const up = (o: Partial<Fl>) => { set({ ...f, ...o }); setN(30); };
  const slow = useDelayed(f);
  const ok = (v: string) => (Math.abs(+v) >= 100 ? v : "");
  return { f, up, n, more: () => setN(n + 30), q: { ...slow, min_odds: ok(slow.min_odds), max_odds: ok(slow.max_odds), books: p.books.join(","), limit: Math.min(200, n) }, reset: () => { set({ ...BLANK }); setN(30); } };
}
export function Filters({ F, facets, s, children }: { F: ReturnType<typeof useFilters>; facets: any; s: any; children?: ReactNode }) {
  const { f, up } = F, [p, setP] = usePrefs(), [open, setOpen] = useState(false);
  const extra = (["player", "team", "date", "side", "min_odds", "max_odds"] as const).filter((k) => f[k]).length, books = s.books.filter((b: any) => b.enabled && (b.lines > 0 || p.books.includes(b.id))).sort((a: any, b: any) => a.rank - b.rank || a.name.localeCompare(b.name));
  const L: [string, string][] = facets?.leagues ?? [], has = f.league && !L.some(([k]) => k === f.league);
  return (
    <div className="oddsf">
      <div className="filters">
        <Select label="Sport" value={f.sport} onChange={(sport) => up({ sport, league: "", market: "", game: "" })}><option value="">All sports</option>{facets?.sports.map((x: string) => <option key={x}>{x}</option>)}</Select>
        <Select label="League" value={f.league} onChange={(league) => up({ league, sport: "", market: "", game: "" })}><option value="">All leagues</option>{has && <option value={f.league}>{s.leagues.find((l: any) => l.id === f.league)?.name ?? f.league.toUpperCase()}</option>}{L.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
        <Select label="Category" value={f.market} onChange={(market) => up({ market })}><option value="">All categories</option>{facets?.markets.map(([k, l]: string[]) => <option key={k + l} value={k}>{l}</option>)}</Select>
        <Select label="Matchup" value={f.game} onChange={(game) => up({ game })}><option value="">All games</option>{facets?.games.map((g: any) => <option key={g.id} value={g.id}>{g.label}, {day(g.start, { weekday: "short" })}</option>)}</Select>
        {children}
        <button className="btn" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Fewer filters" : `More filters${extra ? ` (${extra} on)` : ""}`}</button>
      </div>
      {open && <div className="filters">
        <label className="field"><span>Player</span><input value={f.player} onChange={(e) => up({ player: e.target.value })} placeholder="Name" /></label>
        <label className="field"><span>Team</span><input value={f.team} onChange={(e) => up({ team: e.target.value })} placeholder="Name or short form" /></label>
        <Select label="Date" value={f.date} onChange={(date) => up({ date })}><option value="">Any date</option>{facets?.dates.map((d: string) => <option key={d} value={d}>{day(d)}</option>)}</Select>
        <Select label="Side" value={f.side} onChange={(side) => up({ side })}><option value="">Over and under</option><option value="over">Over</option><option value="under">Under</option></Select>
        <label className="field narrow"><span>Odds from</span><input type="number" step={5} value={f.min_odds} onChange={(e) => up({ min_odds: e.target.value })} placeholder="-150" /></label>
        <label className="field narrow"><span>Odds to</span><input type="number" step={5} value={f.max_odds} onChange={(e) => up({ max_odds: e.target.value })} placeholder="+200" /></label>
        <button className="btn" onClick={F.reset}>Clear filters</button>
      </div>}
      <div className="bookpick" role="group" aria-label="Sportsbooks included"><button aria-pressed={!p.books.length} onClick={() => setP({ books: [] })}>All sportsbooks</button>{books.map((b: any) => <button key={b.id} aria-pressed={p.books.includes(b.id)} onClick={() => setP({ books: p.books.includes(b.id) ? p.books.filter((x) => x !== b.id) : [...p.books, b.id] })}>{b.name}</button>)}</div>
    </div>);
}
export const More = ({ F, total }: { F: { n: number; more: () => void }; total: number }) => (total > F.n && F.n < 200 ? <button className="btn wide" onClick={F.more}>Show more</button> : total > 200 && F.n >= 200 ? <p className="fresh">Showing the first 200. Use the filters to narrow the list.</p> : null);
const Who = ({ x }: { x: Pick<Prop, "player" | "market" | "matchup" | "start" | "league_name"> }) => <div className="pwho"><Img src={x.player.headshot} name={x.player.name} size={44} round /><div><PName p={x.player} market={x.market} /><p>{x.league_name}, {x.matchup}, {day(x.start, { weekday: "short" })} {time(x.start)}</p></div></div>;

// ---------------------------------------------------------------- best prop opportunities
export function OppCard({ x }: { x: Prop }) {
  const { openProp } = useApp(), v = x.value!, a = x.estimate.averages, w = Object.keys(a).filter((k) => /^l\d+$/.test(k) && a[k] != null).slice(0, 4);
  return (
    <article className="pcard ocard">
      <Who x={x} />
      <div className="pcall"><span>{x.market_label}</span><b>{cap(v.side)} {v.line}</b><small>{v.book_name} <strong><Odds v={v.price} /></strong></small></div>
      <dl className="pstats"><div><dt>Projected</dt><dd className="hi">{one(x.estimate.projection)}</dd></div><div><dt>Season</dt><dd>{one(a.season)}</dd></div>{w.map((k) => <div key={k}><dt>Last {k.slice(1)}</dt><dd>{one(a[k])}</dd></div>)}</dl>
      <div className="pprob"><b>{pct(v.p_model)}</b><span>our estimate</span></div>
      <div className="pprob"><b>{pct(v.p_market ?? v.p_implied)}</b><span>{v.one_sided ? "price implies" : "market"}</span></div>
      <div className="pconf"><Confidence v={v.confidence} /><span>model confidence</span></div>
      <div className="psup">
        <p><b>Why</b>We make it {pct(v.p_model)}. {v.one_sided ? `The price needs ${pct(v.p_implied)}, margin included.` : `${v.market_books === 1 ? "The sportsbook" : `${v.market_books} sportsbooks`} at this line make it ${pct(v.p_market)} once their margin is removed.`} Expected value {signed(v.ev)}, or {signed(v.ev_cautious)} once our usual lean is removed and the market gets {pct(1 - v.say)} of the say.</p>
        <p><b>Risk</b>{v.risks.slice(0, 2).join(" ")}</p>
      </div>
      <div className="pact"><span className="score" title="Ranking score out of 100"><b>{v.score}</b>score</span><Age q={{ state: "live", seen_at: v.seen_at }} /><button className="btn why" onClick={() => openProp({ id: x.id })}>Why does this prop have value?</button></div>
    </article>);
}
export function Opportunities() {
  const F = useFilters("props"), [sort, setSort] = useState("score"), [min, setMin] = useState(0);
  const { data, error, reload } = useApi<any>("/odds/opportunities" + qs({ ...F.q, sort, min_score: min }), 60);
  return (
    <Gate title="Best prop opportunities" sub="Props where our estimate beats the sportsbook's price by enough to survive a cautious test. A hot streak alone never qualifies.">{(s) => <>
      <Filters F={F} facets={data?.facets} s={s}>
        <Select label="Minimum score" value={min} onChange={(v) => setMin(+v)}><option value={0}>Any</option><option value={40}>40</option><option value={55}>55</option><option value={70}>70</option></Select>
        <Select label="Sort by" value={sort} onChange={setSort}><option value="score">Overall score</option><option value="ev">Expected value</option><option value="gap">Gap to the market</option><option value="probability">Probability</option><option value="start">Game time</option></Select>
      </Filters>
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={6} /> : <>
        <p className="fresh">{data.total} of {data.examined.toLocaleString()} props qualify.</p>
        {data.rows.length ? <div className="plist">{data.rows.map((x: Prop) => <OppCard key={x.id} x={x} />)}</div> : <Empty title="Nothing qualifies right now"><p>{data.examined ? "Most lines are priced well, so an empty list is normal." : "No upcoming lines have arrived for this selection."}</p></Empty>}
        <More F={F} total={data.total} />
        {data.held.length > 0 && <Panel title="Why the others are not listed"><ul className="tally">{data.held.map((h: any) => <li key={h.id}><b>{h.n.toLocaleString()}</b>{h.why}</li>)}</ul></Panel>}
        <Rules s={s} />
      </>}
      <Responsible />
    </>}</Gate>);
}
const Rules = ({ s }: { s: any }) => <Panel title="How a prop qualifies"><ul className="plain">
  <li>The line was confirmed in the last {s.max_age_minutes} minutes and the game has not started.</li>
  <li>The bookmaker's margin is removed using the prices on both sides, then our estimate must be at least {s.rules.min_gap * 100} points higher than the market's.</li>
  <li>The average return at the offered price must be at least {s.rules.min_ev * 100}%, and still above zero when the market's view counts as much as ours.</li>
  <li>The category must have passed a back-test: {s.rules.min_tests} or more unseen games, better than a plain season average, and percentages within {s.rules.max_calibration_error * 100} points on average.</li>
  <li>Gaps above {s.rules.max_gap * 100} points are held back, because they usually mean the sportsbooks know something the data does not.</li>
</ul></Panel>;

// ---------------------------------------------------------------- comparison
export function QuoteTable({ x, choose, full, line }: { x: Prop; choose?: (q: Quote, side: "over" | "under") => void; full?: boolean; line?: number }) {
  const c = x.compare, best = (q: Quote, s: "over" | "under") => c["best_" + s]?.book === q.book;
  const cell = (q: Quote, s: "over" | "under") => { const inner = <><Odds v={q[s]} />{best(q, s) && <i>Best</i>}{full && q[s] && <small>{pct(s === "over" ? q.over_implied : q.under_implied)}</small>}</>; return <td className={"n" + (best(q, s) ? " best" : "")}>{choose && !snapshot && x.estimate && q.state === "live" && q[s] ? <button className="cellb" onClick={() => choose(q, s)} aria-label={`Analyse ${s} ${q.line} at ${q.book_name}`}>{inner}</button> : inner}</td>; };
  return <div className="tw" tabIndex={0} role="region" aria-label={`Lines for ${x.player.name}, ${x.market_label}`}><table className="quotes"><thead><tr><th>Sportsbook</th><th className="n">Line</th><th className="n" title={full ? "Odds, with the chance at which they break even" : undefined}>Over</th><th className="n" title={full ? "Odds, with the chance at which they break even" : undefined}>Under</th>{x.estimate && <th className="n" title="Our estimate that the over wins at this line">Our over</th>}<th className="n" title="Chance of the over once the margin is removed">Market over</th>{full && <th className="n" title="The first line this app or the feed recorded">Opened at</th>}<th title="When this app last saw the line, and the feed it came from">{snapshot ? "Seen" : "Confirmed"}</th></tr></thead>
    <tbody>{x.quotes.map((q) => <tr key={q.key} className={(q.state === "live" ? "" : "old") + (line === q.line ? " at" : "")}><td><Book q={q} /></td><td className="n"><b>{q.line}</b>{q.state === "live" && c.low !== c.high && q.line !== c.common && (q.line === c.low || q.line === c.high) && <small>{q.line === c.low ? "lowest" : "highest"}</small>}</td>{cell(q, "over")}{cell(q, "under")}{x.estimate && <td className="n">{pct(q.p_over)}</td>}<td className="n">{pct(q.fair_over)}</td>{full && <td className="n">{q.open.line}{q.open.line !== q.line && <small>{q.line > q.open.line ? "▲" : "▼"} {Math.abs(+(q.line - q.open.line).toFixed(2))}</small>}{q.open.line === q.line && <small>{q.price_moves ? "odds moved" : "no change"}</small>}</td>}<td><Age q={q} short /><small>{q.provider_name}</small></td></tr>)}</tbody></table></div>;
}
function Summary({ x }: { x: Prop }) {
  const c = x.compare, b = [["over", c.best_over], ["under", c.best_under]].filter(([, z]) => z) as [string, any][];
  if (!c.books) return <p className="dim">No line has been confirmed recently, so nothing is compared.</p>;
  if (c.books === 1) return <p className="dim">Only {x.quotes.find((q) => q.state === "live")?.book_name ?? "one source"} has a confirmed line. A best price needs at least two.</p>;
  return <p className="dim">{c.line_gap ? <>Lines differ by <b>{c.line_gap}</b>, from {c.low} to {c.high}. </> : <>Every confirmed line is {c.common}. </>}{b.map(([s, z]) => <span key={s}>Best {s}: <b>{z.book_name} {z.line} at <Odds v={z.price} /></b>. </span>)}{c.line_gap > 0 && b.some(([, z]) => z.basis === "estimate") && <>Because the lines differ, best weighs line and price together using our estimate.</>}</p>;
}
export function PropPanel({ x }: { x: Prop }) {
  const { openProp } = useApp();
  return <Panel flush><div className="cmp"><div className="bar tight"><Who x={x} /></div><div className="cmph"><h2>{x.market_label}</h2>{x.estimate ? <span>Projected <b>{one(x.estimate.projection)}</b>, season {one(x.estimate.averages.season)}</span> : <span title={x.no_estimate ?? ""}>No projection</span>}</div><Summary x={x} /></div><QuoteTable x={x} choose={(q, side) => openProp({ id: x.id, book: q.book, side })} />
    <div className="cmpf"><button className="btn sm" onClick={() => openProp({ id: x.id })}>Full analysis</button>{x.value?.qualifies && <span className="st ok">Listed as an opportunity</span>}{!x.estimate && <small>{x.no_estimate}</small>}</div></Panel>;
}
export function Compare() {
  const F = useFilters("compare"), [only, setOnly] = useState<"all" | "differences" | "live">("live"), [sort, setSort] = useState("start");
  const { data, error, reload } = useApi<any>("/odds/board" + qs({ ...F.q, only, sort }), 60);
  return (
    <Gate title="Sportsbook comparison" sub="The same prop at every connected sportsbook. Select a price to analyse that side." right={<Seg label="Show" value={only} onChange={setOnly} options={[["live", "Confirmed lines"], ["differences", "Meaningful differences"], ["all", "Everything"]]} />}>{(s) => <>
      <Filters F={F} facets={data?.facets} s={s}><Select label="Sort by" value={sort} onChange={setSort}><option value="start">Game time</option><option value="gap">Biggest difference</option><option value="books">Most sportsbooks</option><option value="player">Player</option></Select></Filters>
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={6} /> : <>
        <p className="fresh">{data.total.toLocaleString()} props. {data.differences.toLocaleString()} have a meaningful difference: half a unit or more in the line, or 3 points or more in what the same line's odds imply.{data.leaders.length > 0 && <> Best number most often: {data.leaders.slice(0, 3).map(([b, n]: any) => `${b} (${n})`).join(", ")}.</>}</p>
        {data.rows.length ? <div className="cols wide">{data.rows.map((x: Prop) => <PropPanel key={x.id} x={x} />)}</div> : <Empty title="No props match"><p>Try another league, or show everything to include lines that have gone stale.</p></Empty>}
        <More F={F} total={data.total} />
      </>}
      <Responsible />
    </>}</Gate>);
}

// ---------------------------------------------------------------- line movement
export function Moves() {
  const F = useFilters("moves"), [kind, setKind] = useState<"all" | "line" | "price">("all"), [hours, setHours] = useState(0), { openProp } = useApp();
  const { data, error, reload } = useApi<any>("/odds/moves" + qs({ ...F.q, kind, hours }), 60);
  const pair = (r: any) => <><Odds v={r.over} /> / <Odds v={r.under} /></>;
  const cols: Col<any>[] = [
    { key: "p", head: "Player", cell: (r) => <><PName p={r.player} /><small><button className="linkb" onClick={() => openProp({ id: r.prop_id, book: r.book })}>{r.market_label}</button>, {r.matchup}, {day(r.start, { weekday: "short" })}</small></>, sort: (r) => r.player.name },
    { key: "b", head: "Sportsbook", cell: (r) => <>{r.book_name}<small>others mostly {r.others ?? "—"}</small></>, sort: (r) => r.book_name },
    { key: "k", head: "Change", cell: (r) => <span className={"tag " + r.kind}>{r.kind === "line" ? "Line moved" : "Odds only"}</span>, sort: (r) => r.kind },
    { key: "o", head: "First line", num: true, cell: (r) => <>{r.open.line}<small>{pair(r.open)}</small><small>{r.open.source === "provider" ? "opening, from feed" : `first seen ${ago(r.open.at)}`}</small></> },
    { key: "v", head: "Before last change", num: true, cell: (r) => (r.previous ? <>{r.previous.line}<small>{pair(r.previous)}</small></> : "—") },
    { key: "l", head: "Now", num: true, cell: (r) => <><b>{r.line}</b><small>{pair(r)}</small></> },
    { key: "d", head: "Moved by", num: true, cell: (r) => { const d = +(r.line - r.open.line).toFixed(2); return <>{d ? (d > 0 ? "+" : "−") + Math.abs(d) : "0"}<small>{r.toward ? `toward the ${r.toward}` : "no clear lean"}</small></>; }, sort: (r) => Math.abs(r.line - r.open.line) / Math.max(1, r.line) },
    { key: "t", head: "Last change", cell: (r) => <>{ago(r.changed_at)}<small><Age q={r} /></small></>, sort: (r) => r.changed_at },
  ];
  return (
    <Gate title="Line movement" sub="How lines and odds have changed since they opened. A line that moves and odds that move at the same line are counted separately." right={<Seg label="Type of change" value={kind} onChange={setKind} options={[["all", "All"], ["line", "Line moved"], ["price", "Odds only"]]} />}>{(s) => <>
      <Filters F={F} facets={data?.facets} s={s}><Select label="Changed within" value={hours} onChange={(v) => setHours(+v)}><option value={0}>Any time</option><option value={1}>1 hour</option><option value={6}>6 hours</option><option value={24}>24 hours</option></Select></Filters>
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={6} /> : <>
        <p className="fresh">{data.line} lines moved and {data.price} changed odds only, out of {data.watched.toLocaleString()} watched.{data.by_book.length > 0 && <> Most changes: {data.by_book.slice(0, 3).map(([b, n]: any) => `${b} (${n})`).join(", ")}.</>}</p>
        {data.rows.length ? <Panel flush><Table id={(r) => r.key} rows={data.rows} cols={cols} /></Panel> : <Empty title="No changes yet"><p>History starts when this app first sees a line. Earlier moves appear only when the feed supplies the opening line.</p></Empty>}
        <More F={F} total={data.total} />
      </>}
      <Responsible />
    </>}</Gate>);
}

// ---------------------------------------------------------------- the full reasoning
export function PropWhy({ at, close }: { at: { id: string; book?: string; side?: string }; close: () => void }) {
  const [pick, set] = useState(at);
  const { data: x, error, reload } = useApi<any>(`/odds/props/${pick.id}${qs({ book: pick.book, side: pick.side })}`, 60);
  const X = <button className="btn icon x" onClick={close} aria-label="Close analysis" autoFocus>✕</button>;
  if (error && !x) return <div className="dbody">{X}<Failed e={error} retry={reload} /></div>;
  if (!x) return <div className="dbody"><Loading rows={8} /></div>;
  const v: Value | null = x.chosen, W: [string, string][] = [["season", "Season"], ["l5", "Last 5"], ["l10", "Last 10"], ["l20", "Last 20"]], side = v?.side ?? "over";
  const NAME: Record<string, string> = { first: "First seen", line: "Line moved", price: "Odds only", removed: "Taken down", returned: "Back up" };
  return (
    <div className="dbody">
      <header className="dhead"><Img src={x.player.headshot} name={x.player.name} size={56} round /><div><h2><PName p={x.player} market={x.market} /></h2><p>{x.matchup}, {day(x.start)} {time(x.start)}</p></div>{X}</header>
      <div className="dsum">
        <div><span>{x.market_label}</span><b className="big">{v ? `${cap(v.side)} ${v.line}` : x.line}</b></div>
        {v && <><div><span>{v.book_name}</span><b className="big"><Odds v={v.price} /></b></div><div><span>Our estimate</span><b className="big">{pct(v.p_model)}</b></div><div><span>{v.one_sided ? "Price implies" : "Market, no margin"}</span><b className="big">{pct(v.p_market ?? v.p_implied)}</b></div><div><span>Expected value</span><b className="big">{v.ev == null ? <small>Not given</small> : signed(v.ev)}</b></div><div><span>Model confidence</span><Confidence v={v.confidence} /></div></>}
      </div>
      {!x.estimate && <p className="note">{x.no_estimate}</p>}
      {x.estimate && !v && <p className="note">No sportsbook has a confirmed line right now, so the price is not analysed.</p>}
      <Panel title="Every sportsbook" flush><QuoteTable x={x} choose={(q, s) => set({ id: x.id, book: q.book, side: s })} /></Panel>
      {x.history.length > 0 && <Panel title={`Last ${x.history.length} games`}>
        <GameBars data={x.history.map((g: any) => ({ label: day(g.date, { month: "numeric", day: "numeric" }), sub: `${g.home ? "vs" : "at"} ${g.opp}, ${day(g.date)}`, value: g.value }))} line={x.line} under={side === "under"} lineLabel={`Line ${x.line}. Blue games beat it on the ${side}`} />
        <dl className="facts">{W.filter(([k]) => x.record[k]).map(([k, l]) => <div key={k}><dt>{l}</dt><dd>{one(x.record[k].avg)}</dd><small>{side} in {x.record[k][side]} of {x.record[k].n}</small></div>)}{x.estimate && <div><dt>Our projection</dt><dd>{one(x.estimate.projection)}</dd><small>an estimate, not a result</small></div>}</dl>
      </Panel>}
      {x.sections.map((s: any) => <section className="xsec" key={s.id}><h3>{s.title}</h3>{s.text.length > 0 && <p>{s.text.join(" ")}</p>}{s.bullets.length > 0 && <ul>{s.bullets.map((b: string) => <li key={b}>{b}</li>)}</ul>}</section>)}
      {x.drivers && x.estimate && <section className="xsec"><h3>How the projection was built</h3><Drivers start={x.drivers.start} steps={x.drivers.steps} end={x.estimate.projection} unit={x.unit} d={x.estimate.projection < 3 ? 2 : 1} /></section>}
      {v && <section className="xsec"><h3>What makes up the ranking score</h3><div className="ladder">{v.parts.map((c: any) => <div key={c.label}><span>{c.label}</span><em><i style={{ width: `${(c.score / c.max) * 100}%` }} /></em><b>{c.score.toFixed(0)}/{c.max}</b></div>)}</div></section>}
      <section className="xsec"><h3>Line and odds history</h3><Table id={(_, i) => i} max={12} rows={[...x.changes].reverse()} cols={[{ key: "t", head: "Recorded", cell: (r: any) => `${day(r.at, { month: "short", day: "numeric" })} ${time(r.at)}` }, { key: "b", head: "Sportsbook", cell: (r: any) => r.book }, { key: "c", head: "Change", cell: (r: any) => NAME[r.change] }, { key: "l", head: "Line", num: true, cell: (r: any) => r.line }, { key: "o", head: "Over", num: true, cell: (r: any) => <Odds v={r.over} /> }, { key: "u", head: "Under", num: true, cell: (r: any) => <Odds v={r.under} /> }]} /></section>
      {x.projections.length > 1 && <section className="xsec"><h3>How our projection changed</h3><Table id={(_, i) => i} max={8} rows={[...x.projections].reverse()} cols={[{ key: "t", head: "Recorded", cell: (r: any) => `${day(r.at, { month: "short", day: "numeric" })} ${time(r.at)}` }, { key: "p", head: "Projection", num: true, cell: (r: any) => one(r.projection) }, { key: "l", head: "Common line", num: true, cell: (r: any) => r.line }, { key: "o", head: "Our over", num: true, cell: (r: any) => pct(r.p_over) }, { key: "m", head: "Market over", num: true, cell: (r: any) => pct(r.fair_over) }]} /></section>}
      <Responsible />
    </div>);
}

// ---------------------------------------------------------------- historical performance
export function Performance() {
  const { leagues } = useApp(), [lid, setLid] = useState(""), [stage, setStage] = useState<"pick" | "tracked">("pick"), [st, setSt] = useState("all"), [n, setN] = useState(50);
  const { data: s, error, reload } = useApi<any>("/odds/results/summary" + qs({ league: lid }), 300), { data: rows } = useApi<any>("/odds/results" + qs({ stage, league: lid, status: st, limit: n }), 300), { data: old } = useApi<any>("/history/summary" + qs({ league: lid }), 300);
  const d = s?.[stage], o = d?.overall, name = (id: string) => leagues.find((l) => l.id === id)?.name ?? id.toUpperCase();
  const wait = <Empty title="No graded results yet"><p>{d?.counts.recorded ? `${d.counts.recorded.toLocaleString()} recorded so far. They are graded after the games finish.` : "Records start when a sportsbook feed is connected. Each keeps the projection, line and odds as they were at that moment, and nothing is rewritten afterwards."}</p></Empty>;
  return (
    <>
      <Head title="Historical performance" sub="How the estimates have done against real results. Every projection, line and price is frozen when recorded." right={<Select label="League" value={lid} onChange={setLid}><option value="">All leagues</option>{leagues.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select>} />
      {old && <Panel title="Predictions, without sportsbook lines" right={<A to="/history" className="more">See every prediction</A>}>{old.overall ? <div className="tiles"><div><b>{pct(old.overall.hit_rate, 1)}</b><span>came true, of {old.overall.n.toLocaleString()} graded</span></div><div><b>{pct(old.overall.expected, 1)}</b><span>expected by the model</span></div></div> : <p className="dim">{old.counts?.made?.toLocaleString() ?? 0} predictions recorded. None has been graded yet. Back-tests on past seasons are under <A to="/models">Model performance</A>.</p>}</Panel>}
      <div className="bar"><h2>Against sportsbook lines</h2><Seg label="Which records" value={stage} onChange={setStage} options={[["pick", "Listed opportunities"], ["tracked", "Every comparable prop"]]} /></div>
      <p className="fresh">{stage === "pick" ? "Props at the moment they first qualified, at the price shown then." : "Every prop we could compare, on the side our model leaned to, whether or not it was listed. This is the fairer test of the model."}</p>
      {error && !s ? <Failed e={error} retry={reload} /> : !s ? <Loading rows={4} /> : !o ? wait : <>
        <Panel><div className="tiles wide">
          <div><b>{pct(o.hit_rate, 1)}</b><span>won, {o.wins} of {o.n}</span></div><div><b>{pct(o.expected, 1)}</b><span>expected by the model</span></div>
          <div><b>{signed(o.return)}</b><span>average return at the recorded odds{o.return_error != null && `, give or take ${(o.return_error * 196).toFixed(0)} points`}</span></div>
          <div><b>{o.clv == null ? "—" : signed(o.clv)}</b><span>closing-line value{o.clv_n ? `, ${o.clv_n} props` : ", none captured"}</span></div>
          <div><b>{o.beat_close == null ? "—" : pct(o.beat_close)}</b><span>beat the closing line{o.beat_n ? `, ${o.beat_n} props` : ""}</span></div>
        </div>
          <p className="dim">{o.n < 200 && "This sample is too small to judge. "}Typical miss: {o.mae.toFixed(1)} for our projection, {o.line_mae.toFixed(1)} for the sportsbook line.{o.brier_model != null && ` Probability error (lower is better): ${o.brier_model.toFixed(3)} for the model, ${o.brier_market.toFixed(3)} for the market.`} A closing line counts only if it was confirmed within {s.close_within_minutes} minutes of the start. {d.counts.push} pushes and {d.counts.void} voids are left out.</p></Panel>
        {d.calibration.length > 1 && <Panel title="Calibration"><Calibration bins={d.calibration} /></Panel>}
        <Panel title="By category" flush><Table id={(r: any) => r.league + r.market} rows={d.by_market} cols={[{ key: "m", head: "Category", cell: (r: any) => <>{r.label}<small>{name(r.league)}</small></> }, { key: "n", head: "Graded", num: true, cell: (r: any) => r.n, sort: (r: any) => r.n }, { key: "h", head: "Won", num: true, cell: (r: any) => pct(r.hit_rate, 1), sort: (r: any) => r.hit_rate }, { key: "e", head: "Expected", num: true, cell: (r: any) => pct(r.expected, 1) }, { key: "r", head: "Return", num: true, cell: (r: any) => signed(r.return), sort: (r: any) => r.return }, { key: "c", head: "Closing value", num: true, cell: (r: any) => signed(r.clv) }, { key: "a", head: "Typical miss", num: true, cell: (r: any) => <>{r.mae.toFixed(1)}<small>line {r.line_mae.toFixed(1)}</small></> }]} /></Panel>
      </>}
      {rows && (rows.total > 0 || st !== "all") && <Panel title="Every record" flush right={<Select label="Result" value={st} onChange={(v) => { setSt(v); setN(50); }}><option value="all">All</option><option value="win">Won</option><option value="loss">Lost</option><option value="push">Push</option><option value="void">Void</option><option value="pending">Pending</option></Select>}>
        <Table id={(r: any) => r.id} rows={rows.rows} cols={[
          { key: "p", head: "Player", cell: (r: any) => <><A to={`/player/${r.player_id}`} className="plink">{r.player_name}</A><small>{name(r.league_id)}, {day(r.game_start, { month: "short", day: "numeric" })}</small></> }, { key: "c", head: "Prop", cell: (r: any) => <>{cap(r.side)} {r.line}<small>{r.market_label}</small></> },
          { key: "b", head: "Sportsbook", cell: (r: any) => <>{r.book_name} <Odds v={r.price} /><small>{r.provider_name}, {day(r.created_at, { month: "short", day: "numeric" })} {time(r.created_at)}</small></> }, { key: "j", head: "Projection", num: true, cell: (r: any) => one(r.projection) }, { key: "m", head: "Our estimate", num: true, cell: (r: any) => <>{pct(r.p_model)}<small>market {pct(r.p_fair)}</small></> },
          { key: "l", head: "Closing line", num: true, cell: (r: any) => (r.close_line == null ? <small>{r.result === "pending" ? "—" : "not captured"}</small> : <>{r.close_line}<small><Odds v={r.close_over} /> / <Odds v={r.close_under} /></small></>) }, { key: "a", head: "Actual", num: true, cell: (r: any) => r.actual ?? "—" }, { key: "r", head: "Result", cell: (r: any) => <span className={"st " + ({ win: "ok", loss: "bad" } as any)[r.result]}>{({ win: "Won", loss: "Lost", push: "Push", void: "Void", pending: "Pending", awaiting: "Awaiting result" } as any)[r.result]}</span> }]} />
        {rows.total > n && n < 200 && <button className="btn wide" onClick={() => setN(n + 50)}>Show more</button>}</Panel>}
      <Responsible />
    </>);
}

// ---------------------------------------------------------------- pieces for other pages
export function DashProps() {
  const { league, openProp } = useApp(), { data: s } = useOdds();
  const { data } = useApi<any>(s?.connected ? "/odds/opportunities" + qs({ league: league.id, limit: 3 }) : null, 120);
  if (!s) return null;
  return <Panel title="Best prop opportunities" right={<A to="/props" className="more">{s.connected ? "See all" : "Set up"}</A>}>{!s.connected ? <p className="dim">Connect a sportsbook feed to compare real lines with these projections.</p> : !data ? <Loading rows={2} /> : !data.rows.length ? <p className="dim">Nothing qualifies right now, out of {data.examined.toLocaleString()} props examined.</p> : <ul className="mini">{data.rows.map((x: Prop) => <li key={x.id}><div><PName p={x.player} market={x.market} /><small>{cap(x.value!.side)} {x.value!.line} {x.market_label.toLowerCase()}, {x.value!.book_name} <Odds v={x.value!.price} /></small></div><span>{pct(x.value!.p_model)} <small>market {pct(x.value!.p_market ?? x.value!.p_implied)}</small></span><button className="btn sm" onClick={() => openProp({ id: x.id })}>Why</button></li>)}</ul>}</Panel>;
}

