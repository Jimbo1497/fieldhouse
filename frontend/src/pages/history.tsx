import { useEffect, useState } from "react";
import { day, pct, Pred, qs, useApi } from "../api";
import { A } from "../router";
import { Calibration } from "../ui/charts";
import { Empty, Failed, Head, Loading, Panel, Seg, Select, Table, useApp } from "../ui/bits";
import { Rows } from "./predictions";

const cols = (name: string) => [
  { key: "l", head: name, cell: (r: any) => r.label },
  { key: "n", head: "Graded", num: true, cell: (r: any) => r.n, sort: (r: any) => r.n },
  { key: "h", head: "Hit rate", num: true, cell: (r: any) => pct(r.hit_rate, 1), sort: (r: any) => r.hit_rate },
  { key: "e", head: "Expected", num: true, cell: (r: any) => pct(r.expected, 1), sort: (r: any) => r.expected, title: "Average probability given" },
  { key: "m", head: "Avg miss", num: true, cell: (r: any) => r.mae.toFixed(2), sort: (r: any) => r.mae },
  { key: "s", head: "Season avg miss", num: true, cell: (r: any) => r.mae_season_avg?.toFixed(2) ?? "—", title: "What the season average alone would have missed by" },
];

export function History() {
  const { leagues } = useApp();
  const [lg, setLg] = useState(""), [st, setSt] = useState("all"), [mk, setMk] = useState(""), [n, setN] = useState(50);
  const { data: s, error } = useApi<any>("/history/summary" + qs({ league: lg }), 120);
  const { data: h } = useApi<{ total: number; rows: Pred[] }>("/history" + qs({ league: lg, market: mk, status: st, limit: Math.min(n, 200) }), 120);
  const nm = (id: string) => leagues.find((l) => l.id === id)?.name ?? id;
  const mks = lg ? leagues.find((l) => l.id === lg)?.spec?.markets.filter((m) => m.calls) ?? [] : [];
  const o = s?.overall;
  return (
    <>
      <Head title="Prediction history" sub="Every prediction is recorded before the game and graded once. The database itself refuses edits and deletions." />
      <div className="filters">
        <Select label="Sport" value={lg} onChange={(v) => { setLg(v); setMk(""); setN(50); }}><option value="">All sports</option>{leagues.filter((l) => l.spec).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select>
        {mks.length > 0 && <Select label="Category" value={mk} onChange={setMk}><option value="">All categories</option>{mks.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}</Select>}
        <Select label="Status" value={st} onChange={(v) => { setSt(v); setN(50); }}>{["all", "pending", "hit", "miss", "void", "superseded", "withdrawn"].map((x) => <option key={x} value={x}>{x[0].toUpperCase() + x.slice(1)}</option>)}</Select>
      </div>
      {error && !s ? <Failed e={error} /> : !s ? <Loading rows={3} /> : (
        <>
          <div className="tiles wide"><div><b>{s.counts.made}</b><span>Recorded</span></div><div><b>{s.counts.pending}</b><span>Waiting for a result</span></div><div><b>{s.counts.settled}</b><span>Graded</span></div><div><b>{o ? pct(o.hit_rate, 1) : "—"}</b><span>Hit rate</span></div><div><b>{o ? pct(o.expected, 1) : "—"}</b><span>Expected hit rate</span></div><div><b>{s.counts.superseded + s.counts.withdrawn}</b><span>Replaced or withdrawn</span></div></div>
          {!o ? <div className="note"><p>No game with a recorded prediction has finished yet, so there is no live accuracy to report. For how the models did on past games they had not seen, open <A to="/models">Model performance</A>.</p></div> : (
            <div className="cols">
              <Panel title="Probability calibration"><Calibration bins={s.calibration} /></Panel>
              <Panel title="By sport and type" flush><Table id={(r: any) => r.label} rows={[...s.by_league.map((r: any) => ({ ...r, label: nm(r.league) })), ...s.by_kind.map((r: any) => ({ ...r, label: r.kind === "edge" ? "Above or below normal" : "High floor" })), ...s.by_confidence.map((r: any) => ({ ...r, label: r.tier + " confidence" }))]} cols={cols("Group")} /></Panel>
              <Panel title="By statistical category" flush><Table id={(r: any) => r.league + r.market} rows={s.by_market.map((r: any) => ({ ...r, label: `${nm(r.league)} ${r.label}` }))} cols={cols("Category")} /></Panel>
              <Panel title="By day graded" flush><Table id={(r: any) => r.date} rows={s.daily.map((r: any) => ({ ...r, label: day(r.date) })).reverse()} cols={cols("Day")} max={10} /></Panel>
            </div>)}
        </>
      )}
      <Panel title="Record" right={<span className="dim">{h ? `${h.total} entries` : ""}</span>} flush>{!h ? <Loading /> : h.rows.length ? <Rows rows={h.rows} /> : <Empty title="No predictions with this status" />}</Panel>
      {h && h.total > h.rows.length && n < 200 && <button className="btn wide" onClick={() => setN(n + 50)}>Show more</button>}
    </>
  );
}

export function Models() {
  const { league, leagues, setLeague } = useApp();
  const { data: m, error, reload } = useApi<any>(`/models/${league.id}`);
  const [k, setK] = useState("");
  useEffect(() => setK(""), [league.id]);
  if (error && !m) return <Failed e={error} retry={reload} />;
  if (!m) return <Loading rows={8} />;
  const ok = m.markets?.filter((x: any) => !x.insufficient) ?? [];
  const cur = ok.find((x: any) => x.key === k) ?? ok.find((x: any) => x.calls);
  const dur = (x: any) => `${day(x.test_from, { month: "short", day: "numeric", year: "numeric" })} to ${day(x.test_to, { month: "short", day: "numeric", year: "numeric" })}`;
  return (
    <>
      <Head title="Model performance" sub={cur ? `Back-test: models trained on earlier games, then scored on games from ${dur(cur)} that they had not seen.` : undefined} right={<Seg label="League" value={league.id} onChange={setLeague} options={leagues.filter((l) => l.enabled && l.spec).map((l) => [l.id, l.name])} />} />
      {!m.version ? <Empty title="No model has been trained for this league yet"><p>Training runs automatically once enough games are loaded.</p></Empty> : (
        <>
          <p className="fresh">Version {m.version.id}, trained on games through {day(m.version.trained_through)}. {m.note} These figures are a simulation on past games, kept separate from the live record in <A to="/history">Prediction history</A>.</p>
          <Panel title="By category" flush>
            <Table id={(r: any) => r.key} rows={m.markets} cols={[
              { key: "l", head: "Category", cell: (r: any) => <>{r.label}{!r.calls && <small>Input to other models</small>}</> },
              { key: "n", head: "Games tested", num: true, cell: (r: any) => r.insufficient ? "Not enough data" : r.test_rows.toLocaleString(), sort: (r: any) => r.test_rows ?? null },
              { key: "a", head: "Avg miss", num: true, cell: (r: any) => r.mae?.toFixed(2) ?? "—", sort: (r: any) => r.mae ?? null },
              { key: "b", head: "Season avg miss", num: true, cell: (r: any) => r.mae_season_avg?.toFixed(2) ?? "—", title: "Error from using the player's average instead of the model" },
              { key: "s", head: "Improvement", num: true, cell: (r: any) => r.insufficient ? "—" : pct(r.skill_mae, 1), sort: (r: any) => r.skill_mae ?? null },
              { key: "e", head: "Normal-line calls", num: true, cell: (r: any) => r.edge?.n ? <>{pct(r.edge.hit_rate, 1)}<small>{pct(r.edge.expected, 1)} expected, {r.edge.n.toLocaleString()}{r.calls && r.paused.includes("edge") && ". Paused: too far below"}</small></> : "—", sort: (r: any) => r.edge?.hit_rate ?? null },
              { key: "f", head: "High-floor calls", num: true, cell: (r: any) => r.floor?.n ? <>{pct(r.floor.hit_rate, 1)}<small>{pct(r.floor.expected, 1)} expected, {r.floor.n.toLocaleString()}{r.calls && r.paused.includes("floor") && ". Paused: too far below"}</small></> : "—", sort: (r: any) => r.floor?.hit_rate ?? null },
              { key: "c", head: "Calibration gap", num: true, cell: (r: any) => r.insufficient ? "—" : (r.calibration_error * 100).toFixed(1) + " pts", sort: (r: any) => r.calibration_error ?? null, title: "Average distance between predicted and actual frequency" },
            ]} />
          </Panel>
          <div className="cols">
            {cur && <Panel title="Calibration" right={<Select label="Category" value={cur.key} onChange={setK}>{ok.map((x: any) => <option key={x.key} value={x.key}>{x.label}</option>)}</Select>}>
              <Calibration bins={cur.calibration} />
              <details><summary>Show as table</summary><Table id={(r: any) => r.lo} rows={cur.calibration} cols={[{ key: "r", head: "Range", cell: (r: any) => `${pct(r.lo)} to ${pct(r.hi)}` }, { key: "p", head: "Predicted", num: true, cell: (r: any) => pct(r.predicted, 1) }, { key: "a", head: "Actual", num: true, cell: (r: any) => pct(r.actual, 1) }, { key: "n", head: "Cases", num: true, cell: (r: any) => r.n.toLocaleString() }]} /></details>
            </Panel>}
            <Panel title="Game winner model">
              {m.games?.winner_accuracy ? <><div className="tiles"><div><b>{pct(m.games.winner_accuracy, 1)}</b><span>Winners picked</span></div><div><b>{pct(m.games.home_win_rate, 1)}</b><span>Home teams won</span></div><div><b>{m.games.margin_mae.toFixed(1)}</b><span>Avg margin miss</span></div></div><p className="dim">{m.games.n} games. Ratings are refitted every week using only earlier results. Guessing the average margin every time misses by {m.games.margin_mae_home_only.toFixed(1)}.</p></> : <p className="dim">Not enough games to test yet.</p>}
              <h3 className="sub">Method</h3>
              <ul className="plain"><li>Each category has its own model: the average of a Poisson regression and gradient-boosted trees.</li><li>Inputs use only games played before the one being predicted.</li><li>Outcomes follow a negative binomial distribution, whose spread is measured from past misses.</li><li>Probabilities are then corrected against games the model had not seen.</li><li>Models retrain daily when new results arrive, so finished games improve later predictions.</li></ul>
            </Panel>
          </div>
        </>)}
    </>
  );
}
