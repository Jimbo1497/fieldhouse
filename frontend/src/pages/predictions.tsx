import { useState } from "react";
import { api, ApiError, callText, day, fmt, pct, Pred, qs, time, useApi } from "../api";
import { A } from "../router";
import { Drivers, GameBars, Ladder } from "../ui/charts";
import { Confidence, Empty, Failed, Head, Img, Loading, Panel, PlayerLink, PredCard, Seg, Select, statOf, Status, useApp } from "../ui/bits";

export function Top() {
  const { league, leagues } = useApp();
  const [f, set] = useState({ league: league.id, market: "", game: "", kind: "edge", min_confidence: 0, sort: "confidence" });
  const [n, setN] = useState(30);
  const { data, error, reload } = useApi<any>("/predictions" + qs({ ...f, limit: n }), 120);
  const up = (o: Partial<typeof f>) => { set({ ...f, ...o }); setN(30); };
  const on = leagues.filter((l) => l.enabled && l.spec);
  return (
    <>
      <Head title="Top predictions" sub={f.kind === "edge" ? "Lines set at each player's own normal level. A call appears only when tonight's conditions clearly move the odds." : "The highest milestone each player is expected to reach at least four times in five."}
        right={<Seg label="Type of prediction" value={f.kind} onChange={(kind) => up({ kind })} options={[["edge", "Above or below normal"], ["floor", "High floor"]]} />} />
      <div className="filters">
        <Select label="Sport" value={f.league} onChange={(v) => up({ league: v, market: "", game: "" })}><option value="">All sports</option>{on.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select>
        <Select label="Category" value={f.market} onChange={(market) => up({ market })}><option value="">All categories</option>{data?.markets.filter((m: any, i: number, a: any[]) => a.findIndex((x) => x.key === m.key) === i).map((m: any) => <option key={m.key} value={m.key}>{m.label}</option>)}</Select>
        <Select label="Game" value={f.game} onChange={(game) => up({ game })}><option value="">All games</option>{data?.games.map((g: any) => <option key={g.id} value={g.id}>{g.label}, {day(g.start, { weekday: "short" })}</option>)}</Select>
        <Select label="Confidence" value={f.min_confidence} onChange={(v) => up({ min_confidence: +v })}><option value={0}>Any</option><option value={55}>Medium and up</option><option value={75}>High only</option></Select>
        <Select label="Sort by" value={f.sort} onChange={(sort) => up({ sort })}><option value="confidence">Confidence</option><option value="probability">Probability</option>{f.kind === "edge" && <option value="lean">Shift from normal</option>}<option value="start">Game time</option><option value="market">Category</option></Select>
      </div>
      {error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading rows={6} /> : (
        <>
          <p className="fresh">{data.total} prediction{data.total === 1 ? "" : "s"} from {data.considered.toLocaleString()} projections examined.{Object.keys(data.skipped).length > 0 && <> Not projected: {Object.entries(data.skipped).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(", ")}.</>}</p>
          {data.rows.length ? <div className="plist">{data.rows.map((p: Pred) => <PredCard key={p.id} p={p} showLeague={!f.league} />)}</div> : <Empty title="Nothing meets these filters"><p>Predictions are never forced. If the data does not support one, none is shown.</p></Empty>}
          {data.total > data.rows.length && <button className="btn wide" onClick={() => setN(n + 30)}>Show more</button>}
        </>
      )}
    </>
  );
}

export function Why({ id, close }: { id: number; close: () => void }) {
  const { leagues, saved, toggleSave, ai } = useApp();
  const { data: p, error, reload } = useApi<any>(`/predictions/${id}`);
  const [nar, setNar] = useState<{ busy?: boolean; text?: string; err?: string }>({});
  if (error && !p) return <div className="dbody"><button className="btn icon x" onClick={close} aria-label="Close">✕</button><Failed e={error} retry={reload} /></div>;
  if (!p) return <div className="dbody"><Loading rows={8} /></div>;
  const e = p.evidence, spec = leagues.find((l) => l.id === p.league_id)!.spec!, d = p.decimals, sd = statOf(spec, p.market);
  const write = async () => {
    setNar({ busy: true });
    try { setNar({ text: (await api(`/predictions/${id}/narrative`, { method: "POST" })).text }); } catch (x) { setNar({ err: (x as ApiError).message }); }
  };
  const text = nar.text ?? p.narrative?.text;
  return (
    <div className="dbody">
      <header className="dhead">
        <Img src={p.player.headshot} name={p.player.name} size={56} round />
        <div><h2>{p.player.name}</h2><p>{p.team.name} {p.is_home ? "vs" : "at"} {p.opponent.name}, {day(p.game_start)} {time(p.game_start)}</p></div>
        <button className="btn icon x" onClick={close} aria-label="Close analysis" autoFocus>✕</button>
      </header>
      <div className="dsum">
        <div><span>{p.market_label}</span><b className="big">{callText(p)}</b></div>
        <div><span>Probability</span><b className="big">{pct(p.probability)}</b></div>
        <div><span>Projected</span><b className="big">{p.projection.toFixed(d)}</b></div>
        <div><span>Confidence</span><Confidence v={p.confidence} /></div>
      </div>
      {p.status !== "pending" && <p className="note"><Status s={p.outcome?.result ?? p.status} /> {p.outcome?.actual != null ? `Actual result: ${p.outcome.actual}. ` : ""}{p.event?.reason ?? p.outcome?.note ?? ""}</p>}
      <Panel title={`Last ${e.recent.length} games`}>
        <GameBars data={e.recent.map((r: any) => ({ label: day(r.date, { month: "numeric", day: "numeric" }), sub: `${r.home ? "vs" : "at"} ${r.opp}, ${day(r.date)}. ${e.exposure.label}: ${fmt(r.exposure, statOf(spec, e.exposure.stat))}`, value: r.value }))} def={sd} line={p.line} under={p.side === "under"} lineLabel={`Line ${p.line}. Blue games support the call`} />
      </Panel>
      <Panel title="How the projection was built"><Drivers start={e.drivers.start} steps={e.drivers.steps} end={p.projection} unit={p.unit} d={Math.max(...e.drivers.steps.map((s: any) => Math.abs(s.delta))) < 1 ? 2 : 1} /></Panel>
      {p.explanation.sections.map((s: any, i: number) => (
        <section className="xsec" key={s.id}>
          <h3>{s.title}</h3>
          {s.text.length > 0 && <p>{s.text.join(" ")}</p>}
          {s.bullets?.length > 0 && <ul>{s.bullets.map((b: string) => <li key={b}>{b}</li>)}</ul>}
          {s.facts?.length > 0 && <dl className="facts">{s.facts.map((f: any) => <div key={f.label}><dt>{f.label}</dt><dd>{f.value}</dd><small>{f.detail}</small></div>)}</dl>}
          {i === 1 && <><h4>Chance of reaching each milestone</h4><Ladder rows={e.ladder} unit={p.unit.split(" ").length > 2 ? "" : p.unit} mark={p.side === "over" ? p.line + 0.5 : undefined} /></>}
        </section>
      ))}
      <section className="xsec"><h3>What makes up the confidence score</h3><div className="ladder">{e.confidence.map((c: any) => <div key={c.label}><span>{c.label}</span><em><i style={{ width: `${(c.score / c.max) * 100}%` }} /></em><b>{c.score.toFixed(0)}/{c.max}</b></div>)}</div></section>
      <section className="xsec">
        <h3>Written analysis by Claude</h3>
        {text ? text.split(/\n+/).map((t: string, i: number) => <p key={i}>{t}</p>) : !ai ? <p className="dim">Off. Everything above comes straight from the statistical model. To add a written version, set ANTHROPIC_API_KEY on the server.</p> : <><p className="dim">Claude can write this up as prose. It sees only the numbers above, and any text with an unsupported figure is discarded.</p><button className="btn" disabled={nar.busy} onClick={write}>{nar.busy ? "Writing…" : "Write analysis"}</button>{nar.err && <p className="note bad">{nar.err}</p>}</>}
      </section>
      <footer className="dfoot"><span>Recorded {day(p.created_at)} {time(p.created_at)}, model version {p.model_version}. This record cannot be changed.</span><button className="btn" aria-pressed={saved.has(p.id)} onClick={() => toggleSave(p)}>{saved.has(p.id) ? "Saved" : "Save prediction"}</button></footer>
    </div>
  );
}

const Rows = ({ rows }: { rows: Pred[] }) => {
  const { openPred, leagues } = useApp();
  return (
    <div className="tw" tabIndex={0} role="region" aria-label="Predictions table"><table className="hist">
      <thead><tr><th>Player</th><th>Prediction</th><th className="n">Projected</th><th className="n">Actual</th><th className="n">Probability</th><th className="n">Confidence</th><th>Result</th><th>Recorded</th><th /></tr></thead>
      <tbody>{rows.map((p) => <tr key={p.id}><td><PlayerLink p={p.player} /><small>{leagues.find((l) => l.id === p.league_id)?.name}, {p.team.abbr} {p.is_home ? "vs" : "at"} {p.opponent.abbr}, {day(p.game_start, { month: "short", day: "numeric" })}</small></td><td>{callText(p)}<small>{p.market_label}</small></td><td className="n">{p.projection.toFixed(p.decimals)}</td><td className="n">{p.outcome?.actual ?? "—"}</td><td className="n">{pct(p.probability)}</td><td className="n">{p.confidence}</td><td><Status s={p.outcome?.result ?? p.status} /></td><td>{day(p.created_at, { month: "short", day: "numeric" })}</td><td><button className="btn sm" onClick={() => openPred(p.id)}>Why</button></td></tr>)}</tbody>
    </table></div>);
};

export function Saved() {
  const { saved } = useApp();
  const { data, error, reload } = useApi<Pred[]>("/saved?n=" + saved.size, 120);
  return <><Head title="Saved predictions" sub="Kept for this browser. Results fill in after the games." />{error && !data ? <Failed e={error} retry={reload} /> : !data ? <Loading /> : data.length ? <Panel flush><Rows rows={data} /></Panel> : <Empty title="Nothing saved yet"><p>Use the bookmark button on any prediction to keep it here.</p><A to="/top" className="btn">Browse predictions</A></Empty>}</>;
}

export { Rows };
