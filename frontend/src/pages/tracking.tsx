import { useEffect, useState } from "react";
import { ago, day, pct, qs, time, useApi } from "../api";
import { A } from "../router";
import { snapshot } from "../snapshot";
import { GameBars, Spark, Steps } from "../ui/charts";
import { Col, Empty, Failed, Loading, Panel, Seg, Select, Table, useApp } from "../ui/bits";
import { Age, BookMark, cap, Filters, Gate, KIND, More, Odds, one, PName, Prop, QuoteTable, Responsible, useFilters, useKept, useOdds } from "./odds";

interface Tally { n: number; avg: number; over: number; under: number; push: number }
interface Record_ { line: number; season: Tally | null; l5: Tally | null; l10: Tally | null; l20: Tally | null; home: Tally | null; away: Tally | null; opponent: Tally | null; streak: number }
interface Step { at: string; line: number; fair_over: number | null; books: number }
export interface Tracked extends Prop { analysis: Record_ | null; movement: { steps: Step[]; from: Step | null; to: Step | null }; updated_at: string }
interface Full extends Tracked { history: any[]; records: Record<string, Record_>; ladders: { book: string; book_name: string; lines: [number, number | null, number | null][] }[] }
type Side = "over" | "under";

/** How often one side came in. The number says it; the tint only helps the eye. */
function Hit({ t, side }: { t: Tally | null | undefined; side: Side }) {
  if (!t) return <span className="dim">—</span>;
  const r = t[side] / t.n;
  return <span className={"hit" + (t.n < 5 ? "" : r >= 0.6 ? " hi" : r <= 0.4 ? " lo" : "")} title={`${cap(side)} in ${t[side]} of ${t.n}${t.push ? `, ${t.push} exactly on the line` : ""}. Average ${one(t.avg)}`}>{pct(r)}<small>{t[side]} of {t.n}</small></span>;
}
const diff = (v: number) => (Math.abs(v) < 0.05 ? "level" : `${v > 0 ? "+" : "−"}${one(Math.abs(v))}`);
const lineOf = (x: Tracked) => x.analysis?.line ?? x.compare.common ?? x.quotes[0].line;
function Moved({ x }: { x: Tracked }) {
  const { from, to, steps } = x.movement;
  if (!from || !to || steps.length < 2) return <small className="dim">No change</small>;
  const d = +(to.line - from.line).toFixed(2), p = from.fair_over != null && to.fair_over != null && !d ? to.fair_over - from.fair_over : null;
  return <span className="mv" title={`First seen ${day(from.at)} ${time(from.at)}`}>{d ? <>{d > 0 ? "▲" : "▼"} {Math.abs(d)}<small>{from.line} to {to.line}</small></> : p && Math.abs(p) >= 0.005 ? <>{p > 0 ? "▲" : "▼"} {Math.round(Math.abs(p) * 100)} pts<small>over, odds only</small></> : <small className="dim">Back to its start</small>}<Spark v={d ? steps.map((s) => s.line) : steps.map((s) => s.fair_over ?? 0.5)} w={64} h={20} /></span>;
}
const Best = ({ x, s }: { x: Tracked; s: Side }) => {
  const b = x.compare["best_" + s], q = b && x.quotes.find((z) => z.book === b.book), l = x.compare["line_" + s], lb = l?.books?.[0], lq = lb && x.quotes.find((z) => z.book === lb.book);
  if (!b) return <span className="dim" title="A best price needs two sportsbooks with a confirmed price">—</span>;
  return <span className="bestc"><b>{b.line} <Odds v={b.price} /></b><small>{q && <BookMark b={q} />}{b.book_name}</small>{l && l.line !== b.line && <small title={`The easiest number for the ${s}`}>Line {l.line}: {lq && <BookMark b={lq} />}</small>}</span>;
};

// ---------------------------------------------------------------- every tracked prop
export function Tracking() {
  const F = useFilters("tracking"), { openProp } = useApp();
  const [view, setView] = useKept<"odds" | "record">("tracking:view", "odds"), [only, setOnly] = useKept("tracking:only", "live"), [sort, setSort] = useKept("tracking:sort", "start"), [rate, setRate] = useKept("tracking:rate", 0), [win, setWin] = useKept("tracking:win", "l10");
  const { data, error, reload } = useApi<any>("/odds/tracking" + qs({ ...F.q, only, sort, min_rate: rate || "", window: win }), 60);
  const side: Side = F.f.side === "under" ? "under" : "over";
  const who: Col<Tracked> = { key: "p", head: "Player and prop", cell: (x) => <><PName p={x.player} market={x.market} /><small><button className="linkb" onClick={() => openProp({ id: x.id })} title="Open the full analysis">{x.market_label}</button></small><small>{x.team?.abbr ? `${x.team.abbr} ${x.is_home ? "vs" : "at"} ${x.opponent?.abbr ?? "?"}` : x.matchup}, {day(x.start, { weekday: "short" })} {time(x.start)}</small></> };
  const line: Col<Tracked> = { key: "l", head: "Line", num: true, title: "The most common confirmed line", cell: (x) => <><b className="ln1">{lineOf(x)}</b>{x.compare.line_gap > 0 && <small>{x.compare.low} to {x.compare.high}</small>}</> };
  const moved: Col<Tracked> = { key: "m", head: "Movement", cell: (x) => <Moved x={x} /> };
  const seen: Col<Tracked> = { key: "u", head: "Updated", cell: (x) => <Age q={{ state: x.quotes.some((q) => q.state === "live") ? "live" : x.quotes[0].state, seen_at: x.updated_at }} short /> };
  const hit = (k: keyof Record_, head: string): Col<Tracked> => ({ key: k, head, num: true, title: `How often the ${side} came in at this line`, cell: (x) => <Hit t={x.analysis?.[k] as Tally} side={side} /> });
  return (
    <Gate title="Prop tracking" sub="Every player prop with a line, at every connected sportsbook. Select a player for the full profile." right={<Seg label="View" value={view} onChange={setView} options={[["odds", "Odds by sportsbook"], ["record", "Player record"]]} />}>{(s) => {
      const has = new Set<string>((data?.rows ?? []).flatMap((x: Tracked) => x.quotes.map((q) => q.book)));
      const books = s.books.filter((b: any) => has.has(b.id)).sort((a: any, b: any) => a.rank - b.rank || a.name.localeCompare(b.name));
      const cell = (x: Tracked, id: string) => {
        const q = x.quotes.find((z) => z.book === id);
        if (!q) return <span className="dim">—</span>;
        const b = (k: Side) => (x.compare["best_" + k]?.book === id ? " best" : "");
        return <span className={"oc" + (q.state === "live" ? "" : " old")} title={`${q.book_name}: ${q.state === "live" ? "confirmed" : q.state === "stale" ? "stale, last seen" : "taken down, checked"} ${ago(q.seen_at)}`}><span className={b("over").trim()}><i>o</i>{q.line}<em><Odds v={q.over} /></em></span><span className={b("under").trim()}><i>u</i>{q.line}<em><Odds v={q.under} /></em></span>{q.state !== "live" && <small>{q.state === "stale" ? "Stale" : "Taken down"}</small>}</span>;
      };
      const cols: Col<Tracked>[] = view === "odds" ? [who, line, ...(data?.counts.compared ? [{ key: "bo", head: "Best over", cell: (x) => <Best x={x} s="over" /> }, { key: "bu", head: "Best under", cell: (x) => <Best x={x} s="under" /> }] as Col<Tracked>[] : []), hit("l10", `Last 10 ${side}`),
        ...books.map((b: any): Col<Tracked> => ({ key: b.id, head: <span className="bh"><BookMark b={b} />{b.name}</span>, title: KIND[b.kind]?.[1], cell: (x) => cell(x, b.id) })), moved, seen]
        : [who, line, { key: "a", head: "Season average", num: true, title: "Average this season, and its distance from the line", cell: (x) => (x.analysis?.season ? <>{one(x.analysis.season.avg)}<small>{diff(x.analysis.season.avg - x.analysis.line)}</small></> : "—") },
          { key: "e", head: "Projected", num: true, cell: (x) => one(x.estimate?.projection) }, hit("l5", "Last 5"), hit("l10", "Last 10"), hit("l20", "Last 20"), hit("season", "Season"), hit("home", "Home"), hit("away", "Away"), hit("opponent", "This opponent"),
          { key: "s", head: "Run", title: "Games in a row on the same side of the line", cell: (x) => (x.analysis && x.analysis.streak ? <>{Math.abs(x.analysis.streak)} {x.analysis.streak > 0 ? "over" : "under"}</> : "—") },
          { key: "i", head: `Market ${side}`, num: true, title: "Chance the odds imply, with the margin removed", cell: (x) => { const v = x.quotes.find((q) => q.state === "live" && q.line === x.compare.common && q.market_over != null)?.market_over; return v == null ? "—" : pct(side === "over" ? v : 1 - v); } }, moved, seen];
      return <>
        <Filters F={F} facets={data?.facets} s={s}>
          <Select label="Show" value={only} onChange={setOnly}><option value="live">Confirmed lines</option><option value="compared">Two or more sportsbooks</option><option value="differences">Sportsbooks disagree</option><option value="moved">Line or odds moved</option><option value="all">Everything</option></Select>
          <Select label="Sort by" value={sort} onChange={setSort}><option value="start">Game time</option><option value="player">Player</option><option value="books">Most sportsbooks</option><option value="gap">Biggest difference</option><option value="moved">Latest movement</option><option value="updated">Last updated</option><option value="line">Highest line</option><option value="l5">Hit rate, last 5</option><option value="l10">Hit rate, last 10</option><option value="l20">Hit rate, last 20</option><option value="season">Hit rate, season</option><option value="opponent">Hit rate, this opponent</option></Select>
          <Select label="Hit rate at least" value={rate} onChange={(v) => setRate(+v)}><option value={0}>Any</option>{[60, 70, 80, 90].map((v) => <option key={v} value={v}>{v}%</option>)}</Select>
          {rate > 0 && <Select label="Counted over" value={win} onChange={setWin}><option value="l5">Last 5</option><option value="l10">Last 10</option><option value="l20">Last 20</option><option value="season">Season</option><option value="opponent">This opponent</option></Select>}
        </Filters>
        {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={8} /> : <>
          <p className="fresh">{data.total.toLocaleString()} props, {data.players.toLocaleString()} players, {s.sportsbooks ? `${data.books} sportsbook${data.books === 1 ? "" : "s"}` : `${data.books} exchange`}. {data.counts.compared.toLocaleString()} can be compared across two or more. {F.f.side ? "" : "Hit rates sort by whichever side came in more often."}</p>
          {data.rows.length ? <Panel flush><div className="track"><Table id={(x: Tracked) => x.id} rows={data.rows as Tracked[]} cols={cols} /></div></Panel> : <Empty title="No props match"><p>{data.counts.all ? "Loosen a filter, or show everything to include lines that have gone stale." : "No upcoming lines have arrived for this selection. Try another league."}</p></Empty>}
          <More F={F} total={data.total} />
        </>}
        <Responsible />
      </>;
    }}</Gate>);
}

// ---------------------------------------------------------------- the props inside a player's profile
export function PlayerProps({ id, market }: { id: string; market?: string }) {
  const { data, error, reload } = useApi<{ rows: Full[]; max_age_minutes: number }>(`/odds/players/${id}`, 60), { data: s } = useOdds(), { openProp } = useApp();
  const [pick, setPick] = useState(""), [at, setAt] = useState<number | null>(null), [side, setSide] = useState<Side>("over");
  useEffect(() => { setPick(""); setAt(null); }, [id, market]);
  if (error && !data) return snapshot ? null : <Failed e={error} retry={reload} />;
  if (!data) return <Loading rows={4} />;
  const rows = data.rows, x = rows.find((r) => r.id === pick) ?? rows.find((r) => r.market === market) ?? rows[0];
  if (!x) return <Panel title="Props and odds"><p className="dim">{!s?.connected ? <>No odds feed is switched on. <A to="/settings">Open Settings</A></> : <>No connected sportsbook has a line for this player's upcoming games.{!s.sportsbooks && <> Only Kalshi is connected; DraftKings, FanDuel and the rest need a feed key. <A to="/settings">See feeds and prices</A></>}</>}</p></Panel>;
  const own = x.records[String(at)] ? at! : lineOf(x), rec = x.records[String(own)] ?? x.analysis, two = new Set(rows.map((r) => r.start)).size > 1;
  const W: [keyof Record_, string][] = [["l5", "Last 5"], ["l10", "Last 10"], ["l20", "Last 20"], ["season", "Season"], ["home", "Home, this season"], ["away", "Away, this season"], ["opponent", `Against ${x.opponent?.abbr ?? "this opponent"}`]];
  const lines = [...new Set(x.quotes.map((q) => q.line))].sort((a, b) => a - b), n = x.history.length;
  const trend = x.history.map((_, i) => (i < 9 ? null : x.history.slice(i - 9, i + 1).reduce((t, g) => t + g.value, 0) / 10));
  const best = (["over", "under"] as const).map((k) => [k, x.compare["best_" + k], x.compare["line_" + k]] as const).filter(([, b, l]) => b || l), show = Math.min(30, n);
  const live = x.quotes.filter((q) => q.state === "live"), mv = x.movement.steps;
  return (
    <Panel title="Props and odds" right={<A to="/tracking" className="more">All tracked props</A>}>
      <div className="mkts" role="group" aria-label="Prop category">{rows.map((r) => { const t = r.analysis?.l10; return <button key={r.id} aria-pressed={r.id === x.id} onClick={() => { setPick(r.id); setAt(null); }}><span>{r.market_label}</span><b>{lineOf(r)}</b><small>{two ? day(r.start, { weekday: "short" }) + ", " : ""}{t ? `over ${t.over} of last 10` : `${r.compare.books || "no"} live`}</small></button>; })}</div>
      <div className="bar"><div><h3 className="ph">{x.market_label}, line {own}</h3><p className="dim">{x.matchup}, {day(x.start, { weekday: "short", month: "short", day: "numeric" })} {time(x.start)}. {live.length ? live.length === 1 ? `Offered by ${live[0].book_name} only.` : `${live.length} sportsbooks confirmed.` : "No line confirmed recently."}</p></div>
        <div className="bar tight">{lines.length > 1 && <Select label="Count against line" value={own} onChange={(v) => setAt(+v)}>{Object.keys(x.records).map(Number).sort((a, b) => a - b).map((l) => <option key={l} value={l}>{l}{l === lineOf(x) ? ", most common" : ""}</option>)}</Select>}<Seg label="Side" value={side} onChange={setSide} options={[["over", "Over"], ["under", "Under"]]} /></div></div>

      <div className="bleed"><QuoteTable x={x} full line={at == null ? undefined : own} choose={(q, k) => openProp({ id: x.id, book: q.book, side: k })} /></div>
      {best.length > 0 ? <ul className="plain">{best.map(([k, b, l]) => <li key={k}>{b && <>Best {k}: <b>{b.book_name}, {b.line} at <Odds v={b.price} /></b>{b.basis === "estimate" && x.compare.line_gap > 0 ? ", weighing line and price together. " : ". "}</>}{l && <>Easiest line for the {k}: <b>{l.line}</b> at {l.books.length > 4 ? `${l.books.length} sportsbooks` : l.books.map((z: any) => z.book_name).join(", ")}.</>}</li>)}</ul> : <p className="dim">{live.length === 1 ? `Only ${live[0].book_name} has a confirmed price. A best price needs at least two.` : "No price to compare right now."}</p>}

      {rec && rec.season ? <div className="two">
        <div className="tw"><table className="recs"><thead><tr><th>{cap(side)} {own}</th><th className="n">Hit rate</th><th className="n">Over</th><th className="n">Under</th><th className="n">Average</th><th className="n" title="Average minus the line">Against line</th></tr></thead><tbody>{W.filter(([k]) => rec[k]).map(([k, l]) => { const t = rec[k] as Tally; return <tr key={k}><td>{l}<small>{t.n} game{t.n > 1 ? "s" : ""}</small></td><td className="n"><Hit t={t} side={side} /></td><td className="n">{pct(t.over / t.n)}</td><td className="n">{pct(t.under / t.n)}</td><td className="n">{one(t.avg)}</td><td className="n">{diff(t.avg - own)}</td></tr>; })}</tbody></table></div>
        <div><h4>Last {show} games against the line</h4><GameBars height={230} under={side === "under"} line={own} lineLabel={`Line ${own}`} trend={trend.slice(-show)} data={x.history.slice(-show).map((g: any) => ({ label: day(g.date, { month: "numeric", day: "numeric" }), sub: `${g.home ? "vs" : "at"} ${g.opp}, ${day(g.date)}`, value: g.value }))} />
          <p className="key"><span><i className="k1" />{cap(side)}</span><span><i className="k2" />Not {side}</span>{trend.slice(-show).some((v) => v != null) && <span><i className="k3" />10-game average</span>}{rec.streak !== 0 && <span>{Math.abs(rec.streak)} in a row {rec.streak > 0 ? "over" : "under"}</span>}{x.estimate && <span>Our projection {one(x.estimate.projection)}</span>}</p></div>
      </div> : <p className="dim">No games in the loaded seasons to count against this line.</p>}

      <h4>Line movement</h4>
      {mv.length > 1 ? <div className="two"><div><p className="dim">Line, middle of the {x.quotes.some((q) => q.kind === "sportsbook") ? "sportsbooks" : "sources"}</p><Steps data={mv.map((m) => ({ at: m.at, v: m.line, sub: `${m.books} with a line` }))} name="line" /></div><div><p className="dim">Chance of the over that the odds imply, margin removed</p><Steps data={mv.filter((m) => m.fair_over != null).map((m) => ({ at: m.at, v: m.fair_over! * 100, sub: `at line ${m.line}` }))} unit="%" name="implied chance of the over" /></div></div>
        : <p className="dim">No change since the line was first recorded{mv[0] && `, ${day(mv[0].at)} at ${time(mv[0].at)}`}.{!snapshot && " Each change from now on is kept and drawn here."}</p>}
      {x.ladders.length > 0 && <details><summary>Other lines on offer</summary>{x.ladders.map((l) => <div key={l.book}><h4>{l.book_name}</h4><Table id={(r) => r[0]} rows={l.lines} cols={[{ key: "l", head: "Line", cell: (r) => r[0] }, { key: "o", head: "Over", num: true, cell: (r) => <Odds v={r[1]} /> }, { key: "u", head: "Under", num: true, cell: (r) => <Odds v={r[2]} /> }, { key: "h", head: `Last 10 ${side}`, num: true, cell: (r) => <Hit t={x.records[String(r[0])]?.l10} side={side} /> }, { key: "s", head: `Season ${side}`, num: true, cell: (r) => <Hit t={x.records[String(r[0])]?.season} side={side} /> }]} /></div>)}</details>}
      <div className="bar tight"><button className="btn why" onClick={() => openProp({ id: x.id })}>Full analysis</button>{x.value && <span className="dim">Our estimate: {pct(x.value.p_model)} for the {x.value.side}, market {pct(x.value.p_market ?? x.value.p_implied)}. {x.value.qualifies ? "Listed as an opportunity." : x.value.ev != null && x.value.gap > 0.04 ? "Not listed as an opportunity: open the analysis for the reason." : ""}</span>}</div>
    </Panel>);
}
