import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow-condensed/500.css";
import "@fontsource/barlow-condensed/600.css";
import "./styles.css";
import { Component, ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, day, League, time, useApi } from "./api";
import { A, go, Router, useRoute } from "./router";
import { snapshot } from "./snapshot";
import { AppCtx, Dialog, Failed, Loading, useSaved } from "./ui/bits";
import { Dashboard, Games, Incomplete, Injuries } from "./pages/home";
import { Saved, Top, Why } from "./pages/predictions";
import { GamePage, PlayerPage, Players, TeamPage, Teams } from "./pages/entities";
import { History, Models } from "./pages/history";
import { AddSport, Admin } from "./pages/admin";
import { Compare, Moves, Opportunities, Performance, PropWhy } from "./pages/odds";
import { AllSports, Settings } from "./pages/settings";
import { Tracking } from "./pages/tracking";

class Guard extends Component<{ children: ReactNode; k: string }, { e: Error | null }> {
  state = { e: null as Error | null };
  static getDerivedStateFromError(e: Error) { return { e }; }
  componentDidUpdate(p: { k: string }) { if (p.k !== this.props.k && this.state.e) this.setState({ e: null }); }
  render() { return this.state.e ? <Failed e={new ApiError(0, `This page could not be shown (${this.state.e.message}). The rest of the app still works.`)} retry={() => this.setState({ e: null })} /> : this.props.children; }
}

const ICON: Record<string, string> = {
  "/": "M3 3h6v7H3zM11 3h6v4h-6zM11 9h6v8h-6zM3 12h6v5H3z", "/top": "M3 16l5-6 4 3 5-8M13 5h4v4", "/games": "M3 5h14v12H3zM3 9h14M7 3v4M13 3v4", "/players": "M10 10a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7zM3.500 17c.5-3.500 3-5 6.500-5s6 1.500 6.500 5",
  "/teams": "M10 2.500l6.500 2.500v5c0 4-3 6.500-6.500 7.500C6.500 16.500 3.500 14 3.500 10V5z", "/injuries": "M7.500 3h5v4.500H17v5h-4.500V17h-5v-4.500H3v-5h4.500z", "/history": "M10 3a7 7 0 1 1-6.500 4.500M3 3v4.500h4.500M10 6.500V10l3 2", "/saved": "M5 3h10v14l-5-3.500L5 17z", "/models": "M4 17V9M10 17V3M16 17v-6", "/admin": "M3 6h9M16 6h1M3 14h1M8 14h9M14 4v4M6 12v4",
  "/sports": "M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM3 10h14M10 3c-3 3.500-3 10.500 0 14M10 3c3 3.500 3 10.500 0 14", "/props": "M10 3l2 4.500 5 .5-3.700 3.300 1 5L10 13.800 5.700 16.300l1-5L3 8l5-.5z", "/tracking": "M3 3v14h14M6 12l3-4 3 2 5-6M14 4h3v3", "/compare": "M3 5h14M3 10h14M3 15h14M8 3v14", "/moves": "M3 14h4V9h4V6h6M14 3l3 3-3 3", "/performance": "M3 17h14M4 13l4-4 3 2 5-6", "/settings": "M10 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM10 2.500v2M10 15.500v2M2.500 10h2M15.500 10h2M4.700 4.700l1.400 1.400M13.900 13.900l1.400 1.400M4.700 15.300l1.400-1.400M13.900 6.100l1.400-1.400",
};
const GROUPS: [string, [string, string][]][] = [
  ["", [["/", "Dashboard"], ["/sports", "All sports"], ["/top", "Predictions"], ["/games", "Games"], ["/players", "Player research"], ["/teams", "Teams"], ["/injuries", "Injuries"]]],
  ["Sportsbooks", [["/tracking", "Prop tracking"], ["/props", "Best prop opportunities"], ["/compare", "Sportsbook comparison"], ["/moves", "Line movement"]]],
  ["Record", [["/performance", "Historical performance"], ["/history", "Prediction history"], ["/models", "Model performance"], ["/saved", "Saved"]]],
  ["Manage", [["/admin", "Sports and data"], ["/settings", "Settings"]]],
];
const NAV = GROUPS.flatMap(([, x]) => x);
const TABS = ["/", "/top", "/tracking", "/props", "/players"], TAB: Record<string, string> = { "/": "Home", "/top": "Predictions", "/tracking": "Tracking", "/props": "Props", "/players": "Players" };
const Ico = ({ k }: { k: string }) => <svg className="ico" viewBox="0 0 20 20" aria-hidden="true"><path d={ICON[k]} /></svg>;

function Shell() {
  const r = useRoute();
  const { data: L, error, reload } = useApi<{ leagues: League[]; today: string; ai: boolean }>("/leagues", 15);
  const [lid, setLid] = useState(() => { try { return localStorage.getItem("fh-league") ?? "nba"; } catch { return "nba"; } });
  const [msg, setMsg] = useState(""), [pred, setPred] = useState<number | null>(null), [prop, setProp] = useState<{ id: string; book?: string; side?: string } | null>(null), [more, setMore] = useState(false), t = useRef<any>(0);
  const toast = useCallback((m: string) => { setMsg(m); clearTimeout(t.current); t.current = setTimeout(() => setMsg(""), 3500); }, []);
  const [saved, toggleSave] = useSaved(toast);
  const setLeague = useCallback((id: string) => { setLid(id); try { localStorage.setItem("fh-league", id); } catch { /* storage blocked */ } }, []);
  useEffect(() => { setPred(null); setProp(null); setMore(false); }, [r]);
  const [, pg = "", a = "", b = ""] = r.split("/");
  const all = L?.leagues ?? [], on = all.filter((l) => l.enabled), page = "/" + pg;
  const own = ["/player", "/team", "/game"].includes("/" + pg) ? a.split(":")[0] : "";  // a page about one player, team or game belongs to its league
  const league = on.find((l) => l.id === (own || lid)) ?? on[0];
  useEffect(() => { document.title = (NAV.find(([k]) => k === page)?.[1] ?? "Fieldhouse") + (league ? `, ${league.name}` : "") + " | Fieldhouse"; }, [page, league?.name]);
  const ctx = useMemo(() => ({ leagues: all, league: league!, setLeague, today: L?.today ?? "", ai: !!L?.ai, saved, toggleSave, openPred: setPred, openProp: setProp, reload, toast }), [L, league, saved, toggleSave, reload, toast, setLeague]);
  const active = page === "/player" ? "/players" : page === "/team" ? "/teams" : page === "/game" ? "/games" : page;
  const pick = (id: string) => { setLeague(id); if (["/player", "/team", "/game"].includes(page)) go(active); };
  const view = () => {
    if (error && !L) return <Failed e={error} retry={reload} />;
    if (!L) return <Loading rows={8} />;
    if (page === "/admin") return a === "add" ? <AddSport /> : a === "edit" ? <AddSport edit={b} key={b} /> : <Admin />;
    if (page === "/settings") return <Settings />;
    if (page === "/sports") return <AllSports />;
    if (!league) return <Incomplete name="Every league" problems={["All leagues are switched off."]} />;
    if (page === "/player") return <PlayerPage id={a} market={b} key={a} />;
    if (page === "/team") return <TeamPage id={a} key={a} />;
    if (page === "/game") return <GamePage id={a} key={a} />;
    if (page === "/tracking") return <Tracking />;
    if (page === "/props") return <Opportunities />;
    if (page === "/compare") return <Compare />;
    if (page === "/moves") return <Moves />;
    if (page === "/performance") return <Performance />;
    if (page === "/history") return <History />;
    if (page === "/saved") return <Saved />;
    if (page === "/top") return <Top key={league.id} />;
    if (!league.spec || (league.status === "incomplete" && !league.rows && page !== "/")) return <Incomplete name={league.name} problems={league.problems} />;
    const P = ({ "/games": Games, "/players": Players, "/teams": Teams, "/injuries": Injuries, "/models": Models } as Record<string, () => ReactNode>)[page] ?? Dashboard;
    return <P key={league.id + page} />;
  };
  const leagues = <div className="lg" role="group" aria-label="League">{on.map((l) => <button key={l.id} aria-pressed={l.id === league?.id} onClick={() => pick(l.id)}>{l.name}{l.status === "incomplete" && <i title="Integration incomplete">!</i>}</button>)}</div>;
  const link = ([k, l]: [string, string]) => <A key={k} to={k} aria-current={active === k ? "page" : undefined}><Ico k={k} /><span>{l}</span></A>;
  return (
    <AppCtx.Provider value={ctx}>
      <a href="#main" className="skip" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>Skip to content</a>
      <aside className="rail"><A to="/" className="brand"><i>F</i>Fieldhouse</A>{leagues}<nav aria-label="Main">{GROUPS.map(([g, x]) => <div key={g}>{g && <h2>{g}</h2>}{x.map(link)}</div>)}</nav><p>Estimates, not guarantees. Fieldhouse is a research tool and takes no bets. Help with gambling: 1-800-GAMBLER.</p></aside>
      <header className="mob"><A to="/" className="brand"><i>F</i><span>Fieldhouse</span></A>{leagues}</header>
      <main id="main" tabIndex={-1}>
        {snapshot && <div className="snap">Saved copy with real data as of {day(snapshot.at)}, {time(snapshot.at)}. It does not update.</div>}
        <Guard k={r}>{view()}</Guard>
      </main>
      <nav className="tabs" aria-label="Main">{NAV.filter(([k]) => TABS.includes(k)).sort((x, y) => TABS.indexOf(x[0]) - TABS.indexOf(y[0])).map(([k, l]) => link([k, TAB[k] ?? l]))}<button aria-expanded={more} aria-current={!TABS.includes(active) ? "page" : undefined} onClick={() => setMore(!more)}><svg className="ico" viewBox="0 0 20 20" aria-hidden="true"><path d="M3 5h14M3 10h14M3 15h14" /></svg><span>More</span></button></nav>
      {more && <div className="sheet">{NAV.filter(([k]) => !TABS.includes(k)).map(link)}</div>}
      <Dialog open={pred != null} onClose={() => setPred(null)} label="Why this prediction">{pred != null && <Guard k={String(pred)}><Why id={pred} close={() => setPred(null)} /></Guard>}</Dialog>
      <Dialog open={prop != null} onClose={() => setProp(null)} label="Why this prop">{prop != null && <Guard k={prop.id}><PropWhy at={prop} close={() => setProp(null)} /></Guard>}</Dialog>
      <div className={"toast" + (msg ? " on" : "")} role="status">{msg}</div>
    </AppCtx.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<Router><Shell /></Router>);
