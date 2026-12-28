import { useState } from "react";
import { ago, day, Game, pct, Pred, qs, useApi } from "../api";
import { A } from "../router";
import { Empty, Failed, GameGrid, Head, Loading, Mark, Panel, PlayerLink, PredCard, Seg, Status, useApp } from "../ui/bits";
import { DashProps } from "./odds";

export function Freshness({ f, updated }: { f: any; updated: string | null }) {
  return <p className="fresh">Checked {ago(updated)}. Results through {f?.data_through ? day(f.data_through) : "—"}.{f?.unreported_games ? <b> {f.unreported_games} finished games have no player statistics yet.</b> : null}{f?.injury_report ? ` Injury report: ${/^\d/.test(f.injury_report) ? day(f.injury_report) : f.injury_report}.` : ""}</p>;
}
export function Incomplete({ name, problems }: { name: string; problems: string[] }) {
  return <Empty title={`${name} integration is incomplete`}><p>No verified data has been loaded for this league, so there are no statistics or predictions to show.</p>{problems.length > 0 && <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>}<A to="/admin" className="btn">Open Sports and data</A></Empty>;
}

export function Dashboard() {
  const { league } = useApp();
  const { data: d, error, reload } = useApi<any>(`/dashboard${qs({ league: league.id })}`, 60);
  const [tab, setTab] = useState<"today" | "tomorrow" | "upcoming" | "recent" | "">("");
  if (error && !d) return <Failed e={error} retry={reload} />;
  if (!d) return <Loading rows={8} />;
  const spec = league.spec!;
  if (d.status === "incomplete") return <><Head title={league.name} /><Incomplete name={league.name} problems={d.problems} /></>;
  if (d.status === "loading" && !d.rows) return <><Head title={league.name} /><Empty title="Loading this league for the first time"><p>{d.job?.step}. Several seasons are being downloaded and models trained. This page updates by itself.</p></Empty></>;
  const cur = tab || (d.today.length ? "today" : d.tomorrow.length ? "tomorrow" : d.upcoming.length ? "upcoming" : "recent");
  const lists: Record<string, Game[]> = { today: d.today, tomorrow: d.tomorrow, upcoming: d.upcoming, recent: d.recent };
  const inj = d.injuries;
  return (
    <>
      <Head title={`${league.name} dashboard`} sub={<Freshness f={d.freshness} updated={d.last_updated} />} />
      <section aria-label="Games" className="block">
        <div className="bar"><Seg label="Which games" value={cur as any} onChange={setTab} options={[["today", `Today ${d.today.length || ""}`], ["tomorrow", `Tomorrow ${d.tomorrow.length || ""}`], ["upcoming", "Upcoming"], ["recent", "Results"]]} /><A to="/games" className="more">All games</A></div>
        {lists[cur].length ? <GameGrid games={lists[cur]} spec={spec} /> : <Empty title="No games on this day">{d.next_game && <p>The next game is {day(d.next_game)}.</p>}</Empty>}
      </section>
      <section className="block" aria-label="Top predictions">
        <div className="bar"><h2>Strongest predictions</h2><A to="/top" className="more">All {d.open_predictions} open predictions</A></div>
        {d.top.length ? <div className="plist">{d.top.map((p: Pred) => <PredCard key={p.id} p={p} />)}</div> : <Empty title="No predictions right now"><p>Nothing in the coming games clears the evidence threshold, so no call is made.</p></Empty>}
      </section>
      <div className="block"><DashProps /></div>
      <div className="cols">
        <Panel title="Season leaders" right={<A to="/players" className="more">Player statistics</A>}>
          <div className="leaders">{d.leaders.map((l: any) => <div key={l.key}><h3>{l.label}</h3><ol>{l.rows.map((r: any) => r.player && <li key={r.player.id}><Mark t={r.team} size={20} /><PlayerLink p={r.player} /><b>{r.value.toFixed(1)}</b></li>)}</ol></div>)}</div>
        </Panel>
        <Panel title="Injury report" right={<A to="/injuries" className="more">Full report</A>}>
          <div className="tiles"><div><b>{inj.out}</b><span>Out</span></div><div><b>{inj.doubtful}</b><span>Doubtful</span></div><div><b>{inj.questionable}</b><span>Questionable</span></div></div>
          <p className="dim">Players listed out or doubtful are removed from projections, and their usual role is shared among team-mates.</p>
          <h3 className="sub">What feeds this league</h3>
          <ul className="caps">{spec.capabilities.map((c) => <li key={c.name}><Status s={c.status} /><div><b>{c.name}</b><p>{c.detail}</p></div></li>)}</ul>
        </Panel>
      </div>
    </>
  );
}

export function Games() {
  const { league, today } = useApp();
  const [t, setT] = useState<"up" | "past">("up");
  const add = (n: number) => { const d = new Date(today + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  const { data, error, reload } = useApi<Game[]>("/games" + qs(t === "up" ? { league: league.id, date_from: today, date_to: add(9) } : { league: league.id, date_from: add(-10), date_to: add(-1) }), 60);
  const by = new Map<string, Game[]>();
  (t === "past" ? [...(data ?? [])].reverse() : data ?? []).forEach((g) => by.set(g.game_date, [...(by.get(g.game_date) ?? []), g]));
  const name = (d: string) => (d === today ? "Today, " : d === add(1) ? "Tomorrow, " : "") + day(d, { weekday: "long", month: "long", day: "numeric" });
  return (
    <>
      <Head title={`${league.name} games`} right={<Seg label="Period" value={t} onChange={setT} options={[["up", "Upcoming"], ["past", "Results"]]} />} />
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading /> : by.size ? [...by].map(([d, g]) => <section className="block" key={d}><h2 className="dayhead">{name(d)}</h2><GameGrid games={g} spec={league.spec!} /></section>) : <Empty title="No games in this period" />}
    </>
  );
}

export function Injuries() {
  const { league } = useApp();
  const [q, setQ] = useState("");
  const { data, error, reload } = useApi<{ rows: any[]; source: any; exposure: string }>(`/injuries${qs({ league: league.id })}`, 300);
  const ex = league.spec!.stats.find((s) => s.key === league.spec!.exposure)!;
  const rows = (data?.rows ?? []).filter((r) => (r.player.name + (r.team?.name ?? "")).toLowerCase().includes(q.toLowerCase()));
  const by = new Map<string, any[]>();
  rows.forEach((r) => { const k = r.team?.name ?? "No team"; by.set(k, [...(by.get(k) ?? []), r]); });
  return (
    <>
      <Head title={`${league.name} injury report`} sub={data?.source ? `${data.source.source}, ${data.source.data_through ?? "date not given"}. Checked ${ago(data.source.checked_at)}.` : undefined} right={<input className="input" type="search" placeholder="Filter by player or team" aria-label="Filter by player or team" value={q} onChange={(e) => setQ(e.target.value)} />} />
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading /> : !data.source || data.source.status === "unavailable" ? <Empty title="No injury feed connected"><p>Availability is unknown for this league, and predictions carry lower certainty because of it.</p></Empty> : !rows.length ? <Empty title="No matching injuries" /> : (
        <div className="injgrid">{[...by].map(([t, rs]) => (
          <Panel key={t} title={<span className="tline">{rs[0].team && <Mark t={rs[0].team} size={22} />}{rs[0].team ? <A to={`/team/${rs[0].team.id}`}>{t}</A> : t}</span>}>
            <ul className="injl">{rs.map((r: any) => <li key={r.player_id}><div><PlayerLink p={r.player} /> <small>{r.player.position}{r.role != null && ` · ${ex.percent ? pct(r.role) : r.role.toFixed(0)} ${ex.label.toLowerCase()}`}</small></div><Status s={r.availability} /><p>{[r.injury, r.comment, r.expected_return && `Expected back ${day(r.expected_return)}`].filter(Boolean).map((x: string) => x.replace(/[.\s]+$/, "")).join(". ") || r.status}</p></li>)}</ul>
          </Panel>))}</div>)}
    </>
  );
}
