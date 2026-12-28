import { useEffect, useMemo, useState } from "react";
import { api, ApiError, day, fmt, fmt1, Game, pct, Player, Pred, qs, seasonName, Spec, StatDef, Team, time, useApi } from "../api";
import { A, go } from "../router";
import { Drivers, GameBars, Ladder, Spark } from "../ui/charts";
import { Col, Empty, Failed, GameGrid, Head, Img, Loading, Mark, ord, Panel, PlayerLink, PredCard, Seg, Select, statOf, Status, Table, useApp } from "../ui/bits";
import { PlayerProps } from "./tracking";

const statCols = <T extends { stats: Record<string, number | null> }>(defs: StatDef[], f = fmt): Col<T>[] => defs.map((s) => ({ key: s.key, head: s.short, title: s.note ?? s.label, num: true, cell: (r: T) => f(r.stats[s.key], s), sort: (r: T) => r.stats[s.key] ?? null }));

export function Players() {
  const { league } = useApp();
  const spec = league.spec!;
  const [q, setQ] = useState(""), [dq, setDq] = useState(""), [pos, setPos] = useState(""), [sort, setSort] = useState(""), [n, setN] = useState(50);
  useEffect(() => { const t = setTimeout(() => setDq(q.trim()), 200); return () => clearTimeout(t); }, [q]);
  useEffect(() => { setPos(""); setSort(""); setN(50); }, [league.id]);
  const { data, error, reload } = useApi<any>("/players" + qs({ league: league.id, q: dq, position: pos, sort, limit: Math.min(n, 200) }));
  const key = data?.sort as string;
  const defs = useMemo(() => { const k = [...new Set([key, ...spec.headline])].filter(Boolean); return k.map((x) => statOf(spec, x)!).filter(Boolean); }, [key, spec]);
  return (
    <>
      <Head title={`${league.name} players`} sub="Season statistics. Search covers every player with a game in the loaded seasons." />
      <div className="filters">
        <label className="field grow"><span>Search</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Player name" autoComplete="off" /></label>
        <Select label="Position" value={pos} onChange={setPos}><option value="">All positions</option>{data?.positions.map((p: string) => <option key={p}>{p}</option>)}</Select>
        <Select label="Rank by" value={sort || key || ""} onChange={setSort}>{spec.stats.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select>
      </div>
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={10} /> : data.rows.length ? <Panel flush><Table rows={data.rows} id={(r: any) => r.id} cols={[{ key: "p", head: "Player", cell: (r: any) => <span className="tline"><Img src={r.headshot} name={r.name} size={30} round /><span><PlayerLink p={r} /><small>{[r.position, r.team?.abbr].filter(Boolean).join(", ")}</small></span></span> }, { key: "g", head: "GP", num: true, cell: (r: any) => r.games || "—", sort: (r: any) => r.games }, ...statCols<any>(defs)]} /></Panel> : <Empty title="No player found"><p>Check the spelling, or switch leagues.</p></Empty>}
      {data && data.total > data.rows.length && n < 200 && <button className="btn wide" onClick={() => setN(n + 50)}>Show more of {data.total}</button>}
    </>
  );
}

function Projections({ d, spec }: { d: any; spec: Spec }) {
  const ms = spec.markets.filter((m) => d.projections[m.key]);
  const [k, setK] = useState(ms.find((m) => m.calls)?.key ?? ms[0]?.key);
  const [line, setLine] = useState(""), [r, setR] = useState<any>(null);
  useEffect(() => { setLine(""); setR(null); }, [k]);
  const m = ms.find((x) => x.key === k), p = m && d.projections[m.key];
  useEffect(() => {
    if (line === "" || isNaN(+line) || +line < 0) return setR(null);
    const t = setTimeout(() => api("/probability" + qs({ game_id: d.next_game.id, player_id: d.player.id, market: k, line })).then(setR).catch((e: ApiError) => setR({ error: e.message })), 250);
    return () => clearTimeout(t);
  }, [line, k, d]);
  if (!m || !p) return null;
  const sd = statOf(spec, m.key)!, D = Math.max(1, sd.percent ? 3 : sd.decimals);
  return (
    <Panel title="Projections for the next game" right={<Select label="Category" value={k} onChange={setK}>{ms.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</Select>}>
      <div className="projgrid">
        <div>
          <div className="tiles"><div><b>{p.mean.toFixed(D)}</b><span>Projected {m.unit}</span></div><div><b>{p.range.p25}–{p.range.p75}</b><span>Middle half of outcomes</span></div><div><b>{p.range.p10}–{p.range.p90}</b><span>8 in 10 outcomes</span></div></div>
          <Drivers start={p.drivers.start} steps={p.drivers.steps} end={p.mean} unit={m.unit} d={Math.max(D, Math.max(...p.drivers.steps.map((s: any) => Math.abs(s.delta))) < 1 ? 2 : 1)} />
        </div>
        <div>
          <h3 className="sub">Chance of reaching</h3>
          <Ladder rows={p.ladder} unit="" />
          <label className="field calc"><span>Check your own line</span><input type="number" min={0} step={0.5} inputMode="decimal" placeholder={String(p.line)} value={line} onChange={(e) => setLine(e.target.value)} /></label>
          {r && (r.error ? <p className="dim">{r.error}</p> : <p aria-live="polite"><b>{pct(r.over, 1)}</b> chance of more than {r.line} {m.unit}</p>)}
        </div>
      </div>
    </Panel>
  );
}

export function PlayerPage({ id, market }: { id: string; market?: string }) {
  const { leagues, setLeague } = useApp();
  const { data: d, error, reload } = useApi<any>(`/players/${id}`);
  const spec = leagues.find((l) => l.id === (d?.league ?? id.split(":")[0]))?.spec;
  const has = useMemo(() => new Set<string>((d?.log ?? []).flatMap((g: any) => Object.entries(g.stats).filter(([, v]) => v != null && v !== 0).map(([k]) => k))), [d]);
  const [k, setK] = useState(""), [w, setW] = useState("20"), [ha, setHa] = useState<"all" | "home" | "away">("all");
  useEffect(() => setK(""), [id]);
  if (error && !d) return <Failed e={error} retry={reload} />;
  if (!d || !spec) return <Loading rows={10} />;
  const pl = d.player as Player & { team: Team }, defs = spec.stats.filter((s) => has.has(s.key));
  const def = spec.stats.find((s) => s.key === k) ?? defs.find((s) => spec.markets.some((m) => m.key === s.key && m.calls)) ?? defs[0];
  const games = d.log.filter((g: any) => ha === "all" || g.home === (ha === "home")).slice(0, +w).reverse();
  const wk = [...spec.windows.map((x) => "l" + x), "season"].filter((x) => d.windows[x]);
  const sea = d.windows.season?.stats ?? {}, l5 = d.windows.l5?.stats ?? {};
  const head = spec.headline.filter((x) => has.has(x)).slice(0, 6).map((x) => statOf(spec, x)!);
  const nx = d.next_game as Game | null, opp = nx && (nx.home_id === pl.team_id ? nx.away : nx.home);
  const past = (g: Game) => d.opponents.find((o: any) => o.team?.id === (g.home_id === pl.team_id ? g.away_id : g.home_id));
  const vsOpp = opp && d.opponents.find((o: any) => o.team?.id === opp.id);
  return (
    <>
      <button className="back" onClick={() => { setLeague(d.league); go("/players"); }}>Players</button>
      <header className="phero" style={{ borderColor: pl.team?.color ?? undefined }}>
        <Img src={pl.headshot} name={pl.name} size={92} round />
        <div className="pid"><h1>{pl.name}</h1><p>{[spec.name, pl.position, pl.jersey && "#" + pl.jersey].filter(Boolean).join(", ")}{pl.team && <>, <A to={`/team/${pl.team.id}`}>{pl.team.name}</A></>}</p>{d.injury ? <p className="tline"><Status s={d.injury.availability} />{[d.injury.injury, d.injury.comment].filter(Boolean).join(". ")} <small>({d.injury.as_of})</small></p> : <p className="dim">Not on the current injury report</p>}</div>
        <dl className="hstats">{head.map((s) => <div key={s.key} title={s.label}><dt>{s.short}</dt><dd>{fmt(sea[s.key], s)}</dd><small>L5 {fmt(l5[s.key], s)}</small></div>)}</dl>
      </header>
      {nx && opp && <p className="nextup"><b>Next:</b> <A to={`/game/${nx.id}`}>{nx.home_id === pl.team_id ? "vs" : "at"} {opp.name}</A>, {day(nx.start_time!)} {time(nx.start_time)}{vsOpp && <span>. {vsOpp.games} earlier game{vsOpp.games > 1 ? "s" : ""} against them: {head.slice(0, 3).filter((s) => s.key !== spec.exposure).map((s) => `${fmt(vsOpp.stats[s.key], s)} ${s.short}`).join(", ")}</span>}</p>}
      {d.upcoming?.length > 1 && <Panel title="Upcoming games" flush><Table id={(g: any) => g.id} rows={d.upcoming as Game[]} cols={[{ key: "d", head: "Date", cell: (g) => `${day(g.start_time ?? g.game_date, { weekday: "short", month: "short", day: "numeric" })}, ${time(g.start_time)}` }, { key: "o", head: "Opponent", cell: (g) => { const h = g.home_id === pl.team_id, t = h ? g.away : g.home; return <span className="tline"><Mark t={t} size={20} /><A to={`/game/${g.id}`}>{h ? "vs" : "at"} {t.name}</A></span>; } }, ...(d.opponents.length ? [{ key: "n", head: "Games against", num: true, cell: (g: Game) => past(g)?.games ?? 0 } as Col<Game>, ...head.slice(0, 4).map((s): Col<Game> => ({ key: s.key, head: s.short, num: true, title: `${s.label}, average against this opponent`, cell: (g) => { const p = past(g); return p ? fmt(p.stats[s.key], s) : "—"; } }))] : [])]} /></Panel>}
      <PlayerProps id={pl.id} market={market} />
      {d.predictions.length > 0 && <section className="block"><div className="bar"><h2>Open predictions</h2></div><div className="plist">{d.predictions.slice(0, 4).map((p: Pred) => <PredCard key={p.id} p={p} />)}</div></section>}
      {Object.keys(d.projections).length ? <Projections d={d} spec={spec} /> : <div className="note"><p>{d.skip_reason ? `No projection: ${d.skip_reason}.` : "No projection. The player has no upcoming game in range, or no regular role in the data."}</p></div>}
      {!d.log.length ? <Empty title="No games in the loaded seasons" /> : <>
        <Panel title={def ? `${def.label} by game` : "By game"} right={<div className="bar tight"><Select label="Statistic" value={def?.key} onChange={setK}>{defs.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select><Select label="Games" value={w} onChange={setW}>{["10", "20", "40", "82"].map((x) => <option key={x} value={x}>Last {x}</option>)}</Select><Select label="Venue" value={ha} onChange={(v) => setHa(v as any)}><option value="all">All</option><option value="home">Home</option><option value="away">Away</option></Select></div>}>
          <GameBars height={240} def={def} data={games.map((g: any) => ({ label: day(g.date, { month: "numeric", day: "numeric" }), sub: `${g.home ? "vs" : "at"} ${g.opp}, ${day(g.date, { month: "short", day: "numeric", year: "numeric" })}`, value: g.stats[def.key] ?? null }))} line={sea[def.key] ?? undefined} lineLabel={`Season average ${fmt(sea[def.key], def)}`} />
        </Panel>
        <Panel title="Recent form and season" flush>
          <Table id={(r: any) => r.key} rows={defs as any[]} cols={[{ key: "s", head: "Statistic", cell: (s: any) => <>{s.label}{s.note && <small className="wrap">{s.note}</small>}</> }, ...wk.map((x): Col<any> => ({ key: x, head: x === "season" ? `Season (${d.windows[x].games})` : `Last ${x.slice(1)}`, num: true, cell: (s: any) => fmt(d.windows[x].stats[s.key], s) })), { key: "h", head: "Home", num: true, cell: (s: any) => fmt(d.splits.home?.stats[s.key], s) }, { key: "a", head: "Away", num: true, cell: (s: any) => fmt(d.splits.away?.stats[s.key], s) }, { key: "t", head: "Last 15", cell: (s: any) => <Spark v={d.log.slice(0, 15).reverse().map((g: any) => g.stats[s.key]).filter((v: any) => v != null)} /> }]} />
        </Panel>
        <div className="cols">
          <Panel title="By season" flush><Table id={(r: any) => r.season} rows={d.seasons} cols={[{ key: "s", head: "Season", cell: (r: any) => seasonName(r.season, spec) }, { key: "g", head: "GP", num: true, cell: (r: any) => r.games }, ...statCols<any>(head)]} /></Panel>
          <Panel title="Against each opponent" flush><Table max={8} id={(r: any) => r.team?.id} rows={d.opponents} cols={[{ key: "o", head: "Opponent", cell: (r: any) => <span className="tline">{r.team && <Mark t={r.team} size={20} />}{r.team?.abbr}</span> }, { key: "g", head: "GP", num: true, cell: (r: any) => r.games, sort: (r: any) => r.games }, ...statCols<any>(head)]} /></Panel>
        </div>
        <Panel title="Game log" flush><Table max={20} id={(r: any) => r.game_id} rows={d.log} cols={[{ key: "d", head: "Date", cell: (r: any) => day(r.date, { month: "short", day: "numeric", year: "2-digit" }) }, { key: "o", head: "Opp", cell: (r: any) => <A to={`/game/${r.game_id}`}>{r.home ? "vs" : "at"} {r.opp}</A> }, ...statCols<any>(defs.filter((s) => !s.note).slice(0, 16), fmt1)]} /></Panel>
        {d.missed.length > 0 && <Panel title="Recent games missed"><ul className="plain">{d.missed.map((x: any) => <li key={x.date}>{day(x.date)}: {x.note ? x.note[0] + x.note.slice(1).toLowerCase() : "did not play"}</li>)}</ul></Panel>}
      </>}
    </>
  );
}

export function GamePage({ id }: { id: string }) {
  const { leagues } = useApp();
  const { data: g, error, reload } = useApi<any>(`/games/${id}`, 60);
  const [side, setSide] = useState<"away" | "home">("away");
  const spec = leagues.find((l) => l.id === id.split(":")[0])?.spec;
  if (error && !g) return <Failed e={error} retry={reload} />;
  if (!g || !spec) return <Loading rows={10} />;
  const p = g.projection, done = g.status === "final" || g.status === "live", t = g[side] as Team;
  const ms = spec.markets.filter((m) => g.projections.some((r: any) => r.team_id === t.id && r.markets[m.key]));
  const pj = g.projections.filter((r: any) => r.team_id === t.id), box = g.box.filter((r: any) => r.team_id === t.id);
  const sc = (s: "away" | "home") => (done ? g[`${s}_score`] : p?.teams[s][p.score_stat]?.toFixed(1)) ?? "—";
  const inj = g.injuries.filter((r: any) => r.team_id === t.id), sk = (g.skipped ?? []).filter((r: any) => r.team_id === t.id && r.reason !== "Outside the expected rotation");
  const qb = g.meta?.[`${side}_qb_name`];
  const lead = spec.markets.find((m) => m.calls && ms.includes(m)) ?? ms[0];
  const bx = spec.stats.filter((s) => box.some((r: any) => r.stats[s.key])).slice(0, 14);
  return (
    <>
      <button className="back" onClick={() => go("/games")}>Games</button>
      <header className="ghero">
        <div className="gteam"><Mark t={g.away} size={64} /><A to={`/team/${g.away.id}`}>{g.away.name}</A><b>{sc("away")}</b></div>
        <div className="gmid"><span>{done ? g.status_detail || (g.status === "live" ? "Live" : "Final") : g.status === "awaiting" ? "Awaiting result" : "Projected score"}</span><b>{day(g.start_time ?? g.game_date)}</b><span>{time(g.start_time)}</span><span>{[g.venue, g.meta?.tv, g.week && `Week ${g.week}`].filter(Boolean).join(", ")}</span></div>
        <div className="gteam"><Mark t={g.home} size={64} /><A to={`/team/${g.home.id}`}>{g.home.name}</A><b>{sc("home")}</b></div>
      </header>
      {p && !done && <Panel>
        <div className="wp" role="img" aria-label={`${g.away.name} ${pct(1 - p.home_win)} to win, ${g.home.name} ${pct(p.home_win)}`}><i style={{ width: `${(1 - p.home_win) * 100}%` }} /><i /></div>
        <div className="wpl"><span><b>{pct(1 - p.home_win)}</b> {g.away.abbr}</span><span>chance to win</span><span>{g.home.abbr} <b>{pct(p.home_win)}</b></span></div>
        <p className="dim">Expected margin {Math.abs(p.margin).toFixed(1)} for {p.margin >= 0 ? g.home.abbr : g.away.abbr}, with a typical error of {p.margin_sd.toFixed(0)} either way. {p.track_record?.winner_accuracy && `In back-testing this model picked ${pct(p.track_record.winner_accuracy)} of winners.`}</p>
      </Panel>}
      {g.predictions.length > 0 && <section className="block"><div className="bar"><h2>{done ? "Predictions made for this game" : "Strongest predictions in this game"}</h2></div><div className="plist">{g.predictions.slice(0, 6).map((x: Pred) => <PredCard key={x.id} p={x} />)}</div></section>}
      {(g.team_stats.home || g.team_stats.away) && <Panel title="Team comparison" flush><Table id={(s: any) => s.key} rows={spec.team_stats as any[]} cols={[{ key: "s", head: "Statistic", cell: (s: any) => s.label }, ...(["away", "home"] as const).map((k): Col<any> => ({ key: k, head: g[k].abbr, num: true, cell: (s: any) => { const x = g.team_stats[k]; return <>{fmt(x?.stats[s.key], s)}{x?.ranks[s.key] && <small>{ord(x.ranks[s.key])}</small>}</>; } })), ...(p && !done ? (["away", "home"] as const).map((k): Col<any> => ({ key: "p" + k, head: `${g[k].abbr} projected`, num: true, cell: (s: any) => fmt(p.teams[k][s.key], s) })) : [])]} /></Panel>}
      <div className="bar"><h2>{done ? "Box score" : "Player projections"}</h2><Seg label="Team" value={side} onChange={setSide} options={[["away", g.away.abbr], ["home", g.home.abbr]]} /></div>
      {done && box.length > 0 ? <Panel flush><Table id={(r: any) => r.player.id} initial={[spec.exposure, -1]} rows={box} cols={[{ key: "n", head: "Player", cell: (r: any) => <PlayerLink p={r.player} /> }, ...statCols<any>(bx, fmt1)]} /></Panel>
        : pj.length ? <Panel flush><Table id={(r: any) => r.player.id} rows={pj} initial={[lead?.key, -1]} cols={[{ key: "n", head: "Player", cell: (r: any) => <><PlayerLink p={r.player} /><small>{r.player.position}</small></> }, ...ms.map((m): Col<any> => ({ key: m.key, head: m.label, num: true, cell: (r: any) => { const x = r.markets[m.key], s = statOf(spec, m.key)!; return x ? <>{fmt(x.mean, s)}<small>{fmt(x.season, s)} avg</small></> : "—"; }, sort: (r: any) => r.markets[m.key]?.mean ?? null }))]} /></Panel>
          : <Empty title={done ? "Box score not published yet" : "No projections yet"}><p>{done ? "The source usually publishes player statistics by the next morning." : "Player projections appear when the game is close enough and the data supports them."}</p></Empty>}
      {!done && <div className="cols">
        <Panel title={`${t.name} lineup`}>{g.lineups?.[t.id] ? <><ul className="injl">{g.lineups[t.id].map((x: any) => <li key={x.id}><div><PlayerLink p={x} /> <small>{x.position}</small></div><small>{x.starts5} starts in last 5</small></li>)}</ul><p className="dim">Projected from recent starts and the injury report. Not a confirmed lineup.</p></> : qb ? <p>Expected quarterback: <b>{qb}</b>, as listed with the schedule.</p> : <p className="dim">No lineup information is available for this league.</p>}</Panel>
        <Panel title={`${t.name} injuries`}>{inj.length ? <ul className="injl">{inj.map((r: any) => <li key={r.player_id}><div><PlayerLink p={r.player} /> <small>{r.player.position}</small></div><Status s={r.availability} /><p>{[r.injury, r.as_of].filter(Boolean).join(", ")}</p></li>)}</ul> : <p className="dim">No players on the current report.</p>}{sk.some((x: any) => x.reason.startsWith("Only")) && <p className="dim">Too few games for a call: {sk.filter((x: any) => x.reason.startsWith("Only")).map((x: any) => x.name).join(", ")}.</p>}</Panel>
      </div>}
      {g.freshness && !done && <p className="fresh">Results through {day(g.freshness.data_through)}. Injury report {g.freshness.injury_report ?? "not available"}.</p>}
    </>
  );
}

export function Teams() {
  const { league } = useApp();
  const { data, error, reload } = useApi<any[]>(`/teams${qs({ league: league.id })}`);
  return <><Head title={`${league.name} teams`} sub="Season averages per game" />{error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={10} /> : data.length ? <Panel flush><Table id={(r) => r.id} rows={data} cols={[{ key: "t", head: "Team", cell: (r) => <span className="tline"><Mark t={r} size={24} /><A to={`/team/${r.id}`}>{r.name}</A></span>, sort: (r) => r.name }, { key: "w", head: "W–L", num: true, cell: (r) => `${r.wins}–${r.losses}`, sort: (r) => r.wins / Math.max(1, r.games) }, ...statCols<any>(league.spec!.team_stats)]} /></Panel> : <Empty title="No team results yet" />}</>;
}

export function TeamPage({ id }: { id: string }) {
  const { leagues } = useApp();
  const { data: d, error, reload } = useApi<any>(`/teams/${id}`);
  const spec = leagues.find((l) => l.id === (d?.league ?? id.split(":")[0]))?.spec;
  const [k, setK] = useState("");
  if (error && !d) return <Failed e={error} retry={reload} />;
  if (!d || !spec) return <Loading rows={10} />;
  const def = spec.team_stats.find((s) => s.key === k) ?? spec.team_stats[0], s = d.season;
  const res = d.results.filter((g: any) => g.team_stats).slice(0, 30).reverse();
  return (
    <>
      <button className="back" onClick={() => go("/teams")}>Teams</button>
      <header className="phero" style={{ borderColor: d.team.color ?? undefined }}><Mark t={d.team} size={80} /><div className="pid"><h1>{d.team.name}</h1><p>{spec.name}{s && `, ${s.wins}–${s.losses}`}</p></div>
        {s && <dl className="hstats">{spec.team_headline.map((x) => spec.team_stats.find((y) => y.key === x)!).filter(Boolean).map((x) => <div key={x.key} title={x.label}><dt>{x.short}</dt><dd>{fmt(s.stats[x.key], x)}</dd><small>{s.ranks[x.key] ? `${ord(s.ranks[x.key])} of ${s.of}` : ""}</small></div>)}</dl>}</header>
      {d.upcoming.length > 0 && <section className="block"><div className="bar"><h2>Next games</h2></div><GameGrid games={d.upcoming.slice(0, 4)} spec={spec} /></section>}
      {res.length > 0 && <Panel title={`${def.label} by game`} right={<Select label="Statistic" value={def.key} onChange={setK}>{spec.team_stats.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</Select>}><GameBars height={220} def={def} data={res.map((g: any) => ({ label: day(g.game_date, { month: "numeric", day: "numeric" }), sub: `${g.home_id === id ? "vs" : "at"} ${(g.home_id === id ? g.away : g.home).abbr}, ${day(g.game_date)}`, value: g.team_stats[def.key] ?? null }))} line={s?.stats[def.key] ?? undefined} lineLabel={`Season average ${fmt(s?.stats[def.key], def)}`} /></Panel>}
      <Panel title="Roster" flush><Table id={(r: any) => r.id} rows={d.roster} max={15} cols={[{ key: "p", head: "Player", cell: (r: any) => <span className="tline"><Img src={r.headshot} name={r.name} size={28} round /><span><PlayerLink p={r} /><small>{r.position}</small></span></span> }, { key: "g", head: "GP", num: true, cell: (r: any) => r.games, sort: (r: any) => r.games }, ...statCols<any>(spec.headline.map((x) => statOf(spec, x)!))]} /></Panel>
      <div className="cols">
        <Panel title="Results" flush><Table max={10} id={(r: any) => r.id} rows={d.results} cols={[{ key: "d", head: "Date", cell: (r: any) => day(r.game_date) }, { key: "o", head: "Opponent", cell: (r: any) => <A to={`/game/${r.id}`}>{r.home_id === id ? "vs" : "at"} {(r.home_id === id ? r.away : r.home).abbr}</A> }, { key: "s", head: "Score", num: true, cell: (r: any) => { const [a, b] = r.home_id === id ? [r.home_score, r.away_score] : [r.away_score, r.home_score]; return <>{a > b ? "W" : a < b ? "L" : "T"} {a}–{b}</>; } }]} /></Panel>
        <Panel title="Injuries">{d.injuries.length ? <ul className="injl">{d.injuries.map((r: any) => <li key={r.player_id}><div><PlayerLink p={r.player} /></div><Status s={r.availability} /><p>{r.injury}</p></li>)}</ul> : <p className="dim">No players on the current report.</p>}</Panel>
      </div>
    </>
  );
}
