import { FormEvent, ReactNode, useEffect, useState } from "react";
import { admin, ago, api, ApiError, League, useApi } from "../api";
import { A, go } from "../router";
import { snapshot } from "../snapshot";
import { Failed, Head, Loading, Panel, Select, Status, Table, useApp } from "../ui/bits";

export function Unlock({ done }: { done: () => void }) {
  const [v, set] = useState(""), [e, setE] = useState("");
  const go = async (ev: FormEvent) => {
    ev.preventDefault();
    admin.set(v.trim());
    try { await api("/admin/check"); setE(""); done(); } catch (x) { admin.set(""); setE((x as ApiError).message); }
  };
  if (snapshot) return <div className="note"><p>This is a saved copy with frozen data. Turning leagues on, refreshing and adding sports work when the app itself is running.</p></div>;
  return (
    <Panel title="Unlock admin controls"><form className="filters" onSubmit={go}>
      <label className="field grow"><span>Admin token</span><input type="password" value={v} onChange={(x) => set(x.target.value)} autoComplete="off" required /></label>
      <button className="btn main">Unlock</button></form>
      {e && <p className="note bad" role="alert">{e}</p>}
      <p className="dim">The token is ADMIN_TOKEN in the server's environment. If none was set, the server created one in <code>data/admin_token</code>. It stays in this tab only.</p>
    </Panel>);
}

export function Admin() {
  const { leagues, reload, toast } = useApp();
  const [un, setUn] = useState(!!admin.token), [busy, setBusy] = useState("");
  const { data: src, error, reload: again } = useApi<any>("/sources", 8);
  const act = async (id: string, f: () => Promise<any>, msg: string) => {
    setBusy(id);
    try { await f(); toast(msg); } catch (e) { const x = e as ApiError; if (x.status === 401) { admin.set(""); setUn(false); } toast(x.message); }
    setBusy(""); reload(); again();
  };
  const card = (l: League) => {
    const running = l.job && !["idle", "error"].includes(l.job.step);
    return (
      <Panel key={l.id} title={<span className="tline">{l.name}<Status s={l.status === "live" ? "live" : l.status} /></span>} right={un && <label className="switch"><input type="checkbox" checked={l.enabled} disabled={busy === l.id} onChange={() => act(l.id, () => api(`/admin/leagues/${l.id}`, { method: "PATCH", body: { enabled: !l.enabled } }), `${l.name} turned ${l.enabled ? "off" : "on"}`)} /><span>{l.enabled ? "On" : "Off"}</span></label>}>
        <p className="dim">{l.sport}. {l.rows ? `${l.rows.toLocaleString()} player games loaded, through ${l.data_through}. Updated ${ago(l.last_updated)}.` : "No data loaded."} {running && <b>{l.job!.step}…</b>}</p>
        {l.error && <p className="note bad">{l.error}</p>}
        {l.problems.length > 0 && <ul className="plain">{l.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
        <ul className="caps">{l.spec?.capabilities.map((c) => <li key={c.name}><Status s={c.status} /><div><b>{c.name}</b><p>{c.detail}</p></div></li>)}</ul>
        {un && <div className="bar tight">
          <button className="btn" disabled={!!running || busy === l.id} onClick={() => act(l.id, () => api(`/admin/sync/${l.id}`, { method: "POST" }), "Refresh started")}>Refresh data</button>
          <button className="btn" disabled={!!running || busy === l.id} onClick={() => act(l.id, () => api(`/admin/sync/${l.id}?retrain=true`, { method: "POST" }), "Retraining started")}>Retrain models</button>
          {l.kind === "custom" && <><A className="btn" to={`/admin/edit/${l.id}`}>Edit</A><button className="btn" onClick={() => confirm(`Remove ${l.name} and the data loaded for it?`) && act(l.id, () => api(`/admin/leagues/${l.id}`, { method: "DELETE" }), `${l.name} removed`)}>Remove</button></>}
        </div>}
      </Panel>);
  };
  return (
    <>
      <Head title="Sports and data" sub={src ? `Data refreshes every ${src.refresh_minutes} minutes${src.scheduler ? "" : ", currently switched off"}. Each league runs on its own, so a fault in one does not affect the others.` : undefined} right={un ? <A to="/admin/add" className="btn main">Add a sport</A> : undefined} />
      {!un && <Unlock done={() => setUn(true)} />}
      <div className="cols">{leagues.map(card)}</div>
      <Panel title="Every data file" flush>{error && !src ? <Failed e={error} /> : !src ? <Loading /> : <Table id={(r: any) => r.league_id + r.dataset} rows={src.rows} max={25} cols={[
        { key: "l", head: "League", cell: (r: any) => leagues.find((l) => l.id === r.league_id)?.name ?? r.league_id, sort: (r: any) => r.league_id },
        { key: "d", head: "Data", cell: (r: any) => <>{r.dataset}<small>{r.source}</small></> },
        { key: "s", head: "Status", cell: (r: any) => <Status s={r.status} />, sort: (r: any) => r.status },
        { key: "r", head: "Rows", num: true, cell: (r: any) => r.rows?.toLocaleString() ?? "—" },
        { key: "t", head: "Data through", cell: (r: any) => r.data_through ?? "—" },
        { key: "c", head: "Checked", cell: (r: any) => ago(r.checked_at && (r.checked_at.endsWith("Z") ? r.checked_at : r.checked_at + "Z")) },
        { key: "e", head: "Message", cell: (r: any) => <small className="wrap">{r.error ?? r.message ?? ""}</small> }]} />}</Panel>
    </>
  );
}

// ------------------------------------------------------------ Add a sport
const STEPS = ["Sport", "League", "Data source", "Player statistics", "Team statistics", "Advanced metrics", "Historical data", "Models", "Matchup analysis", "Prediction categories"];
const SCHED: [string, string, boolean][] = [["game_id", "Game id", true], ["date", "Date and time", true], ["home", "Home team id", true], ["away", "Away team id", true], ["home_name", "Home team name", false], ["away_name", "Away team name", false], ["home_abbr", "Home abbreviation", false], ["away_abbr", "Away abbreviation", false], ["home_score", "Home score", false], ["away_score", "Away score", false], ["home_logo", "Home logo address", false], ["away_logo", "Away logo address", false], ["status", "Game status", false], ["venue", "Venue", false], ["event", "Event name", false]];
const PLAYER: [string, string, boolean][] = [["game_id", "Game id", true], ["player_id", "Player id", true], ["player_name", "Player name", true], ["team", "Team id", true], ["position", "Position", false]];
const INJ: [string, string, boolean][] = [["player_id", "Player id, same as in the box scores", true], ["status", "Status", true], ["injury", "Injury", false], ["as_of", "Report date", false]];
const slug = (s: string, sep = "-") => s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, sep).replace(new RegExp(`^${sep}+|${sep}+$`, "g"), "");
const BLANK = { id: "", sport: "", name: "", event_format: "teams", connector: { type: "none", source_name: "", schedule_url: "", player_url: "", injuries_url: "", schedule_map: {}, player_map: {}, injuries_map: {}, final_values: [] }, current_season: new Date().getFullYear(), history_seasons: 3, season_spans: false, exposure: "", player_stats: [], team_stats: [], advanced: [], markets: [], position_groups: {}, position_labels: {}, blank_position: "", adjust_opponent: true, adjust_absences: true, horizon_days: 3, min_games: 8 };
type Cfg = Record<string, any>;

const Txt = ({ l, v, on, ph, type = "text", hint, list }: { l: string; v: any; on: (v: string) => void; ph?: string; type?: string; hint?: string; list?: string }) => <label className="field"><span>{l}</span><input type={type} step="any" value={v ?? ""} placeholder={ph} list={list} onChange={(e) => on(e.target.value)} />{hint && <small>{hint}</small>}</label>;
const Chk = ({ l, v, on, hint }: { l: string; v: boolean; on: (v: boolean) => void; hint?: string }) => <label className="check"><input type="checkbox" checked={v} onChange={(e) => on(e.target.checked)} /><span><b>{l}</b>{hint && <small>{hint}</small>}</span></label>;
/** Keeps what is being typed, and hands back the parsed value. */
function Pairs({ l, v, on, ph, hint }: { l: string; v: Record<string, string>; on: (v: Record<string, string>) => void; ph: string; hint: string }) {
  const [t, set] = useState(Object.entries(v).map(([a, b]) => `${a}=${b}`).join(", "));
  return <Txt l={l} v={t} ph={ph} hint={hint} on={(x) => { set(x); on(Object.fromEntries(x.split(",").map((y) => y.split("=").map((z) => z.trim())).filter((y) => y.length === 2 && y[0] && y[1]))); }} />;
}
function List({ l, v, on, ph, num }: { l: string; v: (string | number)[] | null; on: (v: any[]) => void; ph?: string; num?: boolean }) {
  const [t, set] = useState((v ?? []).join(", "));
  return <Txt l={l} v={t} ph={ph} on={(x) => { set(x); on(x.split(",").map((y) => y.trim()).filter(Boolean).map((y) => (num ? +y : y)).filter((y) => !num || !isNaN(y as number))); }} />;
}
function Rows({ rows, on, blank, add, children }: { rows: any[]; on: (r: any[]) => void; blank: any; add: string; children: (r: any, up: (o: any) => void, i: number) => ReactNode }) {
  return <div className="erows">{rows.map((r, i) => <div className="erow" key={r._k ?? (r.key + i)}>{children(r, (o) => on(rows.map((x, j) => (j === i ? { ...x, ...o } : x))), i)}<button type="button" className="btn icon" aria-label={`Remove ${r.label || "row"}`} onClick={() => on(rows.filter((_, j) => j !== i))}>✕</button></div>)}<button type="button" className="btn" onClick={() => on([...rows, { ...blank, _k: crypto.randomUUID() }])}>{add}</button></div>;
}
const withKeys = (c: Cfg): Cfg => { const k = (a: any[]) => a.map((x) => ({ ...x, _k: crypto.randomUUID() })); return { ...structuredClone(BLANK), ...c, connector: { ...BLANK.connector, ...c.connector }, player_stats: k(c.player_stats ?? []), advanced: k(c.advanced ?? []), markets: k(c.markets ?? []) }; };
const strip = (c: Cfg): Cfg => { const k = (a: any[]) => a.map(({ _k, ...x }) => x); return { ...c, player_stats: k(c.player_stats), advanced: k(c.advanced), markets: k(c.markets) }; };

interface Probe { url: string; rows: number; columns: { name: string; type: string; filled: number; sample: string[] }[]; error?: string; busy?: boolean }

export function AddSport({ edit }: { edit?: string }) {
  const { toast, reload, setLeague } = useApp();
  const [un, setUn] = useState(!!admin.token);
  const { data: tpl, error } = useApi<any[]>(un ? "/admin/templates" : null);
  const [c, setC] = useState<Cfg | null>(null), [note, setNote] = useState(""), [step, setStep] = useState(0), [errs, setErrs] = useState<{ where: string; problem: string }[]>([]), [busy, setBusy] = useState(false);
  const [pr, setPr] = useState<Record<string, Probe>>({});
  useEffect(() => { if (edit && un) api(`/admin/leagues/${edit}/config`).then((x) => setC(withKeys(x))).catch((e) => toast(e.message)); }, [edit, un]);
  if (!un) return <><Head title="Add a sport" /><Unlock done={() => setUn(true)} /></>;
  if (error) return <Failed e={error} />;
  if (!tpl || (edit && !c)) return <Loading />;
  if (!c) return (
    <>
      <Head title="Add a sport" sub="Pick a starting point. You can change everything in the next steps." />
      <h2 className="dayhead">Free data source already mapped</h2>
      <div className="tgrid">{tpl.filter((t) => t.verified).map((t) => <button key={t.id} onClick={() => { setC(withKeys(t.config)); setNote(t.needs); }}><b>{t.name}</b><span>{t.sport}</span><Status s="live" /></button>)}</div>
      <h2 className="dayhead">Statistics defined, data source needed</h2>
      <div className="tgrid">{tpl.filter((t) => !t.verified).map((t) => <button key={t.id} onClick={() => { setC(withKeys(t.config)); setNote(t.needs); }}><b>{t.name}</b><span>{t.sport}</span><Status s="missing" /></button>)}<button onClick={() => setC(withKeys({}))}><b>Start from nothing</b><span>Any sport or league</span></button></div>
    </>);
  const up = (o: Cfg) => setC({ ...c, ...o }), cn = c.connector, uc = (o: Cfg) => up({ connector: { ...cn, ...o } });
  const probe = async (k: string) => {
    setPr((p) => ({ ...p, [k]: { url: "", rows: 0, columns: [], busy: true } }));
    try { const r = await api("/admin/probe", { method: "POST", body: { url: cn[k + "_url"], season: c.current_season } }); setPr((p) => ({ ...p, [k]: r })); }
    catch (e) { setPr((p) => ({ ...p, [k]: { url: "", rows: 0, columns: [], error: (e as Error).message } })); }
  };
  const conn = cn.type === "table";
  const map = (k: "schedule" | "player" | "injuries", title: string, fields: [string, string, boolean][], hint: string) => {
    const p = pr[k], cols = p?.columns ?? [], field = c.event_format === "field";
    return (
      <Panel title={title} key={k}>
        <div className="filters"><label className="field grow"><span>File address</span><input type="url" value={cn[k + "_url"]} placeholder="https://…/games_{season}.csv" onChange={(e) => uc({ [k + "_url"]: e.target.value })} /></label><button type="button" className="btn" disabled={!cn[k + "_url"] || p?.busy} onClick={() => probe(k)}>{p?.busy ? "Reading…" : "Read columns"}</button></div>
        <p className="dim">{hint}</p>
        {p?.error && <p className="note bad" role="alert">{p.error}</p>}
        {cols.length > 0 && <p className="fresh">Read {p.rows.toLocaleString()} rows and {cols.length} columns.</p>}
        <datalist id={"cols-" + k}>{cols.map((x) => <option key={x.name} value={x.name}>{x.sample.join(", ")}</option>)}</datalist>
        <div className="mapgrid">{fields.filter(([f]) => !(field && ["home", "away", "team", "home_name", "away_name", "home_abbr", "away_abbr", "home_score", "away_score", "home_logo", "away_logo"].includes(f))).map(([f, l, req]) => {
          const v = cn[k + "_map"][f] ?? "", col = cols.find((x) => x.name === v);
          return <Txt key={f} l={l + (req ? "" : " (optional)")} v={v} list={"cols-" + k} ph="Column name" hint={col ? "e.g. " + col.sample.slice(0, 2).join(", ") : cols.length && v ? "Not in this file" : undefined} on={(x) => uc({ [k + "_map"]: { ...cn[k + "_map"], [f]: x } })} />;
        })}</div>
      </Panel>);
  };
  const statOpts = c.player_stats.filter((s: any) => s.key).map((s: any) => <option key={s.key} value={s.key}>{s.label}</option>);
  const save = async () => {
    setBusy(true); setErrs([]);
    const body = strip(c);
    const clean = (m: any) => Object.fromEntries(Object.entries(m).filter(([, v]) => v));
    body.connector = { ...cn, schedule_map: clean(cn.schedule_map), player_map: clean(cn.player_map), injuries_map: clean(cn.injuries_map) };
    try {
      await api(edit ? `/admin/leagues/${edit}` : "/admin/leagues", { method: edit ? "PUT" : "POST", body });
      toast(conn ? `${c.name} saved. Loading its data now.` : `${c.name} added without a data source.`);
      reload(); setTimeout(() => { setLeague(c.id); go("/admin"); }, 300);
    } catch (e) { const x = e as ApiError; setErrs(Array.isArray(x.detail) ? x.detail : [{ where: "", problem: x.message }]); }
    setBusy(false);
  };
  const bodies: (() => ReactNode)[] = [
    () => <Panel title="Sport"><div className="mapgrid"><Txt l="Sport name" v={c.sport} ph="Hockey" on={(sport) => up({ sport })} /><Select label="How events work" value={c.event_format} onChange={(event_format) => up({ event_format })}><option value="teams">Two sides per game</option><option value="field">Everyone in one event (golf, racing)</option></Select></div></Panel>,
    () => <Panel title="League or competition"><div className="mapgrid"><Txt l="League name" v={c.name} ph="NHL" on={(name) => up({ name, ...(edit ? {} : { id: slug(name) }) })} /><label className="field"><span>Id used in addresses</span><input value={c.id} disabled={!!edit} onChange={(e) => up({ id: slug(e.target.value) })} /></label></div><p className="dim">One sport can hold several leagues. Add each one separately so its models learn only from its own games.</p></Panel>,
    () => <><Panel title="Data source">{note && <p className="note">{note}</p>}<div className="mapgrid"><Select label="Connection" value={cn.type} onChange={(type) => uc({ type })}><option value="none">None yet</option><option value="table">CSV, Parquet or JSON files over HTTPS</option></Select>{conn && <Txt l="Source name shown to users" v={cn.source_name} on={(source_name) => uc({ source_name })} />}</div>{!conn && <p className="dim">You can finish without a source. The league will be marked “Integration incomplete” and will show no statistics until one is connected.</p>}{conn && <p className="dim">In addresses, <code>{"{season}"}</code> becomes the season year. Do not put API keys here; providers that need a key should be connected in server code.</p>}</Panel>
      {conn && <>{map("schedule", "Schedule and results", SCHED, "One row per game.")}<Panel title="Finished games"><List key="fv" l="Status values that mean final" v={cn.final_values} ph="STATUS_FINAL" on={(final_values) => uc({ final_values })} /><p className="dim">Leave empty to treat any game with a score and box score as final.</p></Panel>{map("player", "Player box scores", PLAYER, "One row per player per game.")}{map("injuries", "Injury report (optional)", INJ, "One row per listed player. Without it, availability is unknown and confidence is lowered.")}</>}</>,
    () => <Panel title="Player statistics"><p className="dim">Match each statistic to the column that holds it.</p><Rows rows={c.player_stats} on={(player_stats) => up({ player_stats })} add="Add statistic" blank={{ key: "", label: "", short: "", column: "", parse: "number", group: "Box score", percent: false, decimals: 1, higher_better: true }}>{(r, u) => <><Txt l="Name" v={r.label} on={(label) => u({ label, ...(r.key && r.key !== slug(r.label, "_") ? {} : { key: slug(label, "_") }) })} /><Txt l="Short" v={r.short} on={(short) => u({ short })} /><Txt l="Column" v={r.column} list="cols-player" on={(column) => u({ column })} hint={pr.player?.columns.length && r.column && !pr.player.columns.some((x) => x.name === r.column) ? "Not in this file" : undefined} /><Txt l="Key" v={r.key} on={(key) => u({ key: slug(key, "_") })} /><Select label="Format" value={r.parse} onChange={(parse) => u({ parse })}><option value="number">Number</option><option value="clock">Clock, 18:42</option></Select></>}</Rows><div className="mapgrid"><Select label="Playing-time statistic" value={c.exposure} onChange={(exposure) => up({ exposure })}><option value="">Choose…</option>{statOpts}</Select></div><p className="dim">Minutes, time on ice, laps or similar. It drives expected playing time.</p></Panel>,
    () => <Panel title="Team statistics"><p className="dim">Scores come from the schedule. Tick player statistics to add up per team; both what a team produces and what it allows are tracked.</p><div className="checks">{c.player_stats.filter((s: any) => s.key).map((s: any) => <Chk key={s.key} l={s.label} v={c.team_stats.includes(s.key)} on={(on) => up({ team_stats: on ? [...c.team_stats, s.key] : c.team_stats.filter((x: string) => x !== s.key) })} />)}</div></Panel>,
    () => <Panel title="Advanced metrics"><p className="dim">Formulas use the statistic keys: {c.player_stats.map((s: any) => s.key).filter(Boolean).join(", ") || "none yet"}. Totals are added up before the formula runs, so rates are weighted correctly.</p><Rows rows={c.advanced} on={(advanced) => up({ advanced })} add="Add metric" blank={{ key: "", label: "", short: "", formula: "", percent: false, decimals: 2, higher_better: true }}>{(r, u) => <><Txt l="Name" v={r.label} on={(label) => u({ label, ...(r.key && r.key !== slug(r.label, "_") ? {} : { key: slug(label, "_") }) })} /><Txt l="Short" v={r.short} on={(short) => u({ short })} /><Txt l="Formula" v={r.formula} ph="goals / shots" on={(formula) => u({ formula })} /><Select label="Shown as" value={r.percent ? "p" : "n"} onChange={(v) => u({ percent: v === "p" })}><option value="n">Number</option><option value="p">Percentage</option></Select></>}</Rows></Panel>,
    () => <Panel title="Historical data"><div className="mapgrid"><Txt l="Current season" type="number" v={c.current_season} on={(v) => up({ current_season: +v })} hint="The year used in file addresses" /><Txt l="Seasons to load" type="number" v={c.history_seasons} on={(v) => up({ history_seasons: +v })} hint="1 to 10. More seasons give the models more to learn from." /></div><Chk l="Season spans two calendar years" v={c.season_spans} on={(season_spans) => up({ season_spans })} hint="Shown as 2026-27" /></Panel>,
    () => <Panel title="Models"><p>Each prediction category gets its own model, trained and tested only on this league's games. Nothing is shared with other sports.</p><div className="mapgrid"><Txt l="Games a player needs before a call" type="number" v={c.min_games} on={(v) => up({ min_games: +v })} /><Txt l="Days ahead to project" type="number" v={c.horizon_days} on={(v) => up({ horizon_days: +v })} hint="1 to 14" /></div></Panel>,
    () => <Panel title="Matchup analysis"><div className="checks">{c.event_format === "teams" && <Chk l="Adjust for the opponent" v={c.adjust_opponent} on={(adjust_opponent) => up({ adjust_opponent })} hint="Uses what each team allows, overall and to each position" />}{c.event_format === "teams" && <Chk l="Adjust for missing team-mates" v={c.adjust_absences} on={(adjust_absences) => up({ adjust_absences })} hint="Turn off for sports where team-mates do not share playing time" />}</div><div className="mapgrid" key={c.id + "pos"}><Pairs l="Group positions" v={c.position_groups} on={(position_groups) => up({ position_groups })} ph="PG=G, SG=G" hint="Source position = group used in matchups" /><Pairs l="Group names" v={c.position_labels} on={(position_labels) => up({ position_labels })} ph="G=guards, F=forwards" hint="Used in explanations" /><Txt l="An empty position means" v={c.blank_position} on={(blank_position) => up({ blank_position })} hint="Some sources leave one position blank" /></div></Panel>,
    () => <><Panel title="Prediction categories"><Rows rows={c.markets} on={(markets) => up({ markets })} add="Add category" blank={{ key: "", label: "", unit: "", min_average: 1, positions: null, milestones: [] }}>{(r, u) => <><Select label="Statistic" value={r.key} onChange={(key) => { const s = c.player_stats.find((x: any) => x.key === key); u({ key, label: r.label || s?.label || "", unit: r.unit || s?.label.toLowerCase() || "" }); }}><option value="">Choose…</option>{statOpts}</Select><Txt l="Name" v={r.label} on={(label) => u({ label })} /><Txt l="Unit" v={r.unit} on={(unit) => u({ unit })} /><Txt l="Minimum average" type="number" v={r.min_average} on={(v) => u({ min_average: +v })} /><List l="Milestones" num v={r.milestones} ph="1, 2, 3" on={(milestones) => u({ milestones })} /><List l="Positions" v={r.positions} ph="All" on={(p) => u({ positions: p.length ? p : null })} /></>}</Rows></Panel>
      <Panel title="Review"><dl className="facts"><div><dt>League</dt><dd>{c.name || "—"}</dd><small>{c.sport}</small></div><div><dt>Data</dt><dd>{conn ? "Connected" : "None"}</dd><small>{conn ? cn.source_name : "Will show as integration incomplete"}</small></div><div><dt>Statistics</dt><dd>{c.player_stats.length + c.advanced.length}</dd><small>{c.advanced.length} from formulas</small></div><div><dt>Categories</dt><dd>{c.markets.length}</dd></div></dl></Panel></>,
  ];
  return (
    <>
      <button className="back" onClick={() => (edit ? go("/admin") : setC(null))}>{edit ? "Sports and data" : "Starting points"}</button>
      <Head title={edit ? `Edit ${c.name}` : c.name ? `Add ${c.name}` : "Add a sport"} sub={`Step ${step + 1} of ${STEPS.length}`} />
      <div className="wiz">
        <ol className="steps">{STEPS.map((s, i) => <li key={s}><button aria-current={i === step ? "step" : undefined} onClick={() => setStep(i)}><i>{i + 1}</i>{s}</button></li>)}</ol>
        <div>
          {bodies[step]()}
          {errs.length > 0 && <div className="note bad" role="alert"><p><b>Fix these before saving:</b></p><ul>{errs.map((e, i) => <li key={i}>{e.where && <code>{e.where}</code>} {e.problem}</li>)}</ul></div>}
          <div className="bar"><button className="btn" disabled={!step} onClick={() => setStep(step - 1)}>Back</button>{step < 9 ? <button className="btn main" onClick={() => setStep(step + 1)}>Next: {STEPS[step + 1].toLowerCase()}</button> : <button className="btn main" disabled={busy} onClick={save}>{busy ? "Saving…" : edit ? "Save and reload data" : "Add this league"}</button>}</div>
        </div>
      </div>
    </>
  );
}
