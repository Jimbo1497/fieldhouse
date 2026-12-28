import { useState } from "react";
import { admin, ago, api, ApiError, day, time, useApi } from "../api";
import { usePrefs } from "../prefs";
import { A } from "../router";
import { snapshot } from "../snapshot";
import { Failed, Head, Loading, Panel, Seg, Status, Table, useApp } from "../ui/bits";
import { Unlock } from "./admin";
import { BookMark, KIND, Responsible, useOdds } from "./odds";

const at = (s: string | null) => (s ? `${day(s, { month: "short", day: "numeric" })}, ${time(s)}` : "never");

const Plans = ({ p }: { p: any }) => <details><summary>Plans and prices</summary><Table id={(x: any) => x.name} rows={p.plans} cols={[{ key: "n", head: "Plan", cell: (x: any) => x.name }, { key: "p", head: "Price", cell: (x: any) => x.price }, { key: "g", head: "What it gives", cell: (x: any) => <small className="wrap">{x.gives}</small> }]} /><p className="dim">Read on the provider's site on {day(p.plans_checked)}. Prices change: check there before buying.</p></details>;

function Provider({ p, info, leagues, act, busy }: { p: any; info: any; leagues: any[]; act: (f: () => Promise<any>, m: string) => void; busy: boolean }) {
  const [key, setKey] = useState(""), [c, setC] = useState<any>(null), v = c ?? p.config, u = `/admin/odds/providers/${p.id}`, can = leagues.filter((l) => l.providers.includes(p.id));
  const cost = v.leagues.map((l: string) => `${can.find((x) => x.id === l)?.name}: ${p.cost_per_game[l]}`).join(", "), days = p.usage?.days ?? 30, d = p.last_day;
  const bad = Object.entries(p.report ?? {}).filter(([l]) => p.config.leagues.includes(l)) as [string, any][];
  return (
    <Panel title={<span className="tline">{p.name}<Status s={!p.key && !p.keyless ? "missing" : !p.enabled ? "unavailable" : p.status === "error" ? "error" : p.last_success ? "live" : "pending"} /></span>} right={<label className="switch"><input type="checkbox" checked={p.enabled} disabled={busy} onChange={() => act(() => api(u, { method: "PATCH", body: { enabled: !p.enabled } }), `${p.name} turned ${p.enabled ? "off" : "on"}`)} /><span>{p.enabled ? "On" : "Off"}</span></label>}>
      <p>{info.covers}</p><p className="dim">{info.needs} {info.limits} {!p.keyless && <><a href={info.signup} target="_blank" rel="noreferrer">Get a key</a>, </>}<a href={info.docs} target="_blank" rel="noreferrer">{p.keyless ? "Documentation" : "documentation"}</a>.</p>
      {p.error && <p className="note bad" role="alert">{p.error}</p>}
      {p.keyless ? null : p.key === "environment" ? <p className="note">The key comes from {info.env} on the server. Change it there.</p> : (
        <form className="filters" onSubmit={(e) => { e.preventDefault(); act(async () => { await api(u, { method: "PATCH", body: { key } }); setKey(""); await api(u + "/test", { method: "POST" }); }, "Key saved and accepted by the provider"); }}>
          <label className="field grow"><span>{p.key ? "Replace the saved key" : "API key"}</span><input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={p.key ? "A key is saved, encrypted" : "Paste the key"} required /></label>
          <button className="btn main" disabled={busy || !key.trim()}>Save and check</button>
          {p.key && <button type="button" className="btn" disabled={busy} onClick={() => confirm(`Remove the saved ${p.name} key? Lines stop updating.`) && act(() => api(u + "/key", { method: "DELETE" }), "Key removed")}>Remove key</button>}
        </form>)}
      <dl className="facts">
        <div><dt>Last successful update</dt><dd className="sm">{p.last_success ? ago(p.last_success) : "never"}</dd></div>
        <div><dt>Next update</dt><dd className="sm">{p.running ? "running now" : p.key && p.enabled ? (p.next_due ? at(p.next_due) : "within a minute") : "—"}</dd></div>
        <div><dt>{days === 1 ? "Used today" : days === 7 ? "Used this week" : "Used this month"}</dt><dd className="sm">{p.usage?.used != null ? `${p.usage.used.toLocaleString()}${p.usage.limit ? ` of ${p.usage.limit.toLocaleString()}` : ""}` : "—"}</dd><small>{p.unit}</small></div>
        <div><dt>Left for today</dt><dd className="sm">{p.today_left ?? "—"}</dd><small>{p.keyless ? "no quota" : days === 1 ? "the plan counts by day" : "spread over the plan's period"}</small></div>
        <div><dt>Last 24 hours</dt><dd className="sm">{d.pulls ? `${d.pulls} update${d.pulls > 1 ? "s" : ""}` : "none"}</dd><small>{d.pulls ? `${d.failed} failed, ${d.changes.toLocaleString()} changes, ${d.seconds} s each` : "no response times yet"}</small></div>
        <div><dt>Sportsbooks asked for</dt><dd className="sm">{p.books_asked} of {p.books_known}</dd></div>
      </dl>
      <h4>Leagues to update</h4>
      <div className="checks">{can.map((l) => <label className="check" key={l.id}><input type="checkbox" checked={v.leagues.includes(l.id)} onChange={(e) => setC({ ...v, leagues: e.target.checked ? [...v.leagues, l.id] : v.leagues.filter((x: string) => x !== l.id) })} /><span><b>{l.name}</b></span></label>)}</div>
      <div className="filters">
        <label className="field narrow"><span>Minutes between updates</span><input type="number" min={2} max={1440} value={v.poll_minutes} onChange={(e) => setC({ ...v, poll_minutes: +e.target.value })} /></label>
        <label className="field narrow"><span>Monthly limit, {p.unit}</span><input type="number" min={0} value={v.monthly_cap ?? ""} placeholder="The plan's own" onChange={(e) => setC({ ...v, monthly_cap: e.target.value === "" ? null : +e.target.value })} /></label>
        {p.book_step && <label className="field narrow"><span>Sportsbooks per request</span><input type="number" min={1} max={60} value={v.book_limit} onChange={(e) => setC({ ...v, book_limit: +e.target.value })} /></label>}
        <button className="btn" disabled={busy || !c} onClick={() => act(async () => { await api(u, { method: "PATCH", body: { leagues: v.leagues, poll_minutes: v.poll_minutes, monthly_cap: v.monthly_cap, ...(p.book_step ? { book_limit: v.book_limit } : {}) } }); setC(null); }, "Feed settings saved")}>Save settings</button>
      </div>
      {!p.keyless && <p className="dim">Cost {p.per === "refresh" ? "for each update of a league" : "per game for each update"}, in {p.unit}: {cost || "no league chosen"}. {p.book_step ? `Every ${p.book_step} sportsbooks cost the full price again. ` : ""}When the plan is small, updates slow down to last and the soonest games come first.</p>}
      <Plans p={info} />
      <div className="bar tight"><button className="btn" disabled={busy || (!p.key && !p.keyless)} onClick={() => act(() => api(u + "/test", { method: "POST" }), "The connection works")}>Check connection</button><button className="btn" disabled={busy || (!p.key && !p.keyless) || !p.enabled || p.running} onClick={() => act(() => api(u + "/refresh", { method: "POST" }), "Update started")}>{p.running ? "Updating…" : "Update now"}</button></div>
      {bad.length > 0 && <details><summary>What the last update found</summary><ul className="plain">{bad.map(([l, r]) => <li key={l}><b>{can.find((x) => x.id === l)?.name ?? l}</b>: {r.note ?? r.error ?? `${r.games} of ${r.games_offered} games, ${r.lines} lines, ${r.changes} changes.`}{r.games_unmatched?.length > 0 && ` Games not in our schedule: ${r.games_unmatched.join("; ")}.`}{r.players_unmatched?.length > 0 && ` Players not matched, so shown without a projection: ${r.players_unmatched.join(", ")}.`}{r.unknown && Object.keys(r.unknown).length > 0 && ` Markets not recognised and left out: ${Object.keys(r.unknown).join(", ")}.`}</li>)}</ul></details>}
    </Panel>);
}

export function Settings() {
  const { data: gate } = useApi<{ login: boolean }>(snapshot ? null : "/session");
  const { toast } = useApp(), [pf, setPf] = usePrefs(), { data: s, error, reload } = useOdds();
  const [un, setUn] = useState(!!admin.token && !snapshot), [busy, setBusy] = useState(false);
  const { data: a, error: ae, reload: again } = useApi<any>(un ? "/admin/odds" : null, 10);
  const act = async (f: () => Promise<any>, msg: string) => {
    setBusy(true);
    try { await f(); toast(msg); } catch (e) { const x = e as ApiError; if (x.status === 401) { admin.set(""); setUn(false); } toast(x.message); }
    setBusy(false); again(); reload();
  };
  if (error && !s) return <Failed e={error} retry={reload} />;
  if (!s) return <Loading rows={8} />;
  return (
    <>
      <Head title="Settings" sub="Odds display, sportsbooks and data feeds." right={gate?.login ? <form method="post" action="/logout"><button className="btn">Sign out</button></form> : undefined} />
      <Panel title="Your display"><p className="dim">Kept in this browser only.</p>
        <div className="bar tight"><Seg label="Odds format" value={pf.format} onChange={(format) => setPf({ format })} options={[["american", "American (+150)"], ["decimal", "Decimal (2.50)"]]} /></div>
        <h4>Sportsbooks to include</h4><p className="dim">Pick the ones you can use where you are. With none picked, all are included.</p>
        <div className="checks">{[...s.books].filter((b: any) => b.enabled).sort((a: any, b: any) => a.rank - b.rank || a.name.localeCompare(b.name)).map((b: any) => <label className="check" key={b.id}><input type="checkbox" checked={pf.books.includes(b.id)} onChange={(e) => setPf({ books: e.target.checked ? [...pf.books, b.id] : pf.books.filter((x) => x !== b.id) })} /><span className="book"><BookMark b={b} /><b>{b.name}</b></span></label>)}</div>
      </Panel>
      <h2 className="dayhead">Odds feeds</h2>
      <p className="fresh">Several feeds can run together. The app merges them into one prop and keeps the freshest quote for each sportsbook. Keys stay encrypted on the server.</p>
      {!un ? <><Unlock done={() => setUn(true)} /><div className="cols">{s.providers.map((p: any) => <Panel key={p.id} title={<span className="tline">{p.name}<Status s={p.connected ? (p.status === "error" ? "error" : "live") : "missing"} /></span>}><p>{p.covers}</p><p className="dim">{p.needs} {p.limits} <a href={p.docs} target="_blank" rel="noreferrer">Documentation</a></p><Plans p={p} /><p className="dim">Last successful update: {p.last_success ? ago(p.last_success) : "never"}.</p></Panel>)}</div></>
        : ae && !a ? <Failed e={ae} retry={again} /> : !a ? <Loading /> : <div className="cols">{a.providers.map((p: any) => <Provider key={p.id} p={p} info={s.providers.find((x: any) => x.id === p.id)} leagues={s.leagues} act={act} busy={busy} />)}</div>}
      <Panel title="Sportsbooks" flush><Table id={(b: any) => b.id} rows={s.books} cols={[
        { key: "n", head: "Sportsbook", cell: (b: any) => <><span className="book"><BookMark b={b} /><span>{b.name}</span></span>{(KIND[b.kind] || b.offshore) && <small>{[KIND[b.kind]?.[0], b.offshore && "Offshore: not licensed by any US state"].filter(Boolean).join(". ")}</small>}{b.note && <small className="wrap">{b.note}</small>}{!b.known && <small className="wrap">Offered by a feed. Turn it on to include it.</small>}</> },
        { key: "f", head: "Arrives through", cell: (b: any) => <small className="wrap">{b.feeds.join(", ") || "a connected feed"}</small> }, { key: "l", head: "Upcoming lines", num: true, cell: (b: any) => b.lines.toLocaleString() }, { key: "s", head: "Last seen in a feed", cell: (b: any) => (b.last_seen ? ago(b.last_seen) : "never") },
        { key: "o", head: "Included", cell: (b: any) => (un ? <label className="switch"><input type="checkbox" checked={b.enabled} disabled={busy} aria-label={`Include ${b.name}`} onChange={() => act(() => api(`/admin/odds/books/${b.id}`, { method: "PATCH", body: { enabled: !b.enabled } }), `${b.name} turned ${b.enabled ? "off" : "on"}`)} /><span>{b.enabled ? "On" : "Off"}</span></label> : b.enabled ? "On" : "Off") }]} /></Panel>
      <Panel title="Looked into and not connected" flush><Table id={(x: any) => x.name} rows={s.not_connected} cols={[{ key: "n", head: "Source", cell: (x: any) => <a href={x.url} target="_blank" rel="noreferrer">{x.name}</a> }, { key: "w", head: "Why", cell: (x: any) => <small className="wrap long">{x.why}</small> }]} /></Panel>
      {a && <Panel title="Feed errors" flush={a.errors.length > 0}>{a.errors.length ? <Table id={(_, i) => i} max={10} rows={a.errors} cols={[{ key: "t", head: "When", cell: (e: any) => at(e.at) }, { key: "p", head: "Feed", cell: (e: any) => e.provider }, { key: "l", head: "League", cell: (e: any) => e.league?.toUpperCase() ?? "—" }, { key: "m", head: "Message", cell: (e: any) => <small className="wrap">{e.message}</small> }]} /> : <p className="dim">None recorded.</p>}</Panel>}
      <Panel title="Statistics sources" right={<A to="/admin" className="more">Sports and data</A>}><p className="dim">Leagues, statistics feeds, model training and adding a sport are on their own page.</p></Panel>
      <Panel title="Using this responsibly"><Responsible /></Panel>
    </>);
}

export function AllSports() {
  const { leagues, setLeague, today } = useApp(), { data: s } = useOdds();
  return (
    <>
      <Head title="All sports" sub="Every league in the app, and what each one has." right={snapshot ? undefined : <A to="/admin/add" className="btn">Add a sport</A>} />
      <div className="cols">{leagues.map((l) => { const o = s?.leagues.find((x: any) => x.id === l.id); return (
        <Panel key={l.id} title={<span className="tline">{l.name}<Status s={l.enabled ? l.status : "unavailable"} /></span>}>
          <p className="dim">{l.sport}. {l.rows ? `${l.rows.toLocaleString()} player games, through ${l.data_through}.` : "No data loaded yet."}{!l.enabled && " Switched off."}</p>
          <p className="dim">{l.spec ? `Projects ${l.spec.markets.filter((m) => m.calls).map((m) => m.label.toLowerCase()).join(", ")}.` : l.error}</p>
          <p className="dim">{!o ? "No sportsbook markets are defined for this league yet." : s.providers.some((p: any) => p.connected && !p.keyless && p.leagues.includes(l.id)) ? "Sportsbook lines are connected." : s.providers.some((p: any) => p.connected && p.leagues.includes(l.id)) ? "Kalshi lines are connected. Sportsbooks need a feed key, under Settings." : "Sportsbook lines can be switched on under Settings."}</p>
          {l.enabled && <div className="bar tight"><A to="/" className="btn sm" onClick={() => setLeague(l.id)}>Dashboard</A><A to="/top" className="btn sm" onClick={() => setLeague(l.id)}>Predictions</A><A to="/props" className="btn sm" onClick={() => setLeague(l.id)}>Props</A><A to="/players" className="btn sm" onClick={() => setLeague(l.id)}>Players</A></div>}
        </Panel>); })}</div>
      {s && <Panel title="Sports with prop markets ready" flush><Table id={(x: any) => x.id} rows={s.leagues} cols={[{ key: "n", head: "League", cell: (x: any) => <>{x.name}<small>{x.sport}</small></> }, { key: "m", head: "Markets understood", cell: (x: any) => <small className="wrap long">{x.markets.map((m: any) => m.label).join(", ")}</small> }, { key: "p", head: "Feeds that may carry it", cell: (x: any) => x.providers.map((p: string) => s.providers.find((y: any) => y.id === p).name).join(", ") }, { key: "s", head: "Statistics", cell: (x: any) => (leagues.some((l) => l.id === x.id && l.rows) ? "Loaded" : "Not added: lines only") }]} /></Panel>}
      <p className="fresh">{today && `Today is ${day(today)}. `}Only markets a sportsbook really offers are shown on the props pages.</p>
    </>);
}
