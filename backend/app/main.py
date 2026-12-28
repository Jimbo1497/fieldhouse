import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select

from . import login, worker
from .config import ROOT, settings
from .core.modeling import paused
from .core import engine as eng
from .core import narrative, registry, tracking
from .core.explain import explain
from .core.http import FetchError, fetch
from .core.module import Sync, aggregate, clean, local_date, per_game, read_games
from .odds import api as odds_api
from .odds import collect
from .db import init_db, session, upsert, utcnow
from .models import (Game, GameProjection, Injury, League, ModelVersion, Narrative, Outcome, Player, PlayerGame, Prediction, PredictionEvent,
                     Projection, SavedPrediction, SourceSync, Team, TeamGame)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("fieldhouse")


# ---------------------------------------------------------------- lifecycle

def refresh_all():
    for lid in registry.enabled():
        try:
            worker.refresh(lid)
        except Exception:  # already logged; one league must not stop the next
            continue


def live_all():
    from .core import espn
    if settings().enable_espn:
        for lid, path in (("nba", "basketball/nba"), ("nfl", "football/nfl")):
            if lid in registry.enabled():
                espn.sync_scores(registry.get(lid), Sync(lid), path)


@asynccontextmanager
async def lifespan(_):
    init_db()
    registry.load_all()
    collect.setup()
    settings()
    sched = None
    if settings().enable_scheduler:
        from apscheduler.schedulers.background import BackgroundScheduler
        sched = BackgroundScheduler(timezone="UTC", job_defaults={"coalesce": True, "max_instances": 1})
        sched.add_job(refresh_all, "interval", minutes=settings().refresh_minutes, next_run_time=datetime.now().astimezone())
        sched.add_job(live_all, "interval", minutes=settings().live_minutes)
        sched.add_job(collect.tick, "interval", minutes=1)
        sched.start()
    yield
    if sched:
        sched.shutdown(wait=False)


app = FastAPI(title="Fieldhouse", version="1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)
if settings().cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings().cors_origins.split(",")], allow_methods=["*"], allow_headers=["*"])
_seen: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def guard(request: Request, call_next):
    if stop := await login.gate(request):
        return stop
    if request.url.path.startswith("/api/"):
        ip, now = request.client.host if request.client else "?", time.monotonic()
        q = _seen[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= settings().api_rate_per_minute:
            return JSONResponse({"detail": "Too many requests. Wait a moment and try again."}, 429, {"Retry-After": "10"})
        q.append(now)
        if len(_seen) > 5000:
            for k in [k for k, v in _seen.items() if not v or now - v[-1] > 60]:
                _seen.pop(k, None)
    r = await call_next(request)
    r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"})
    return r


@app.exception_handler(Exception)
async def oops(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Something went wrong on the server. The error has been logged."}, 500)


api = APIRouter(prefix="/api")


# ---------------------------------------------------------------- helpers

def rowdict(o, *skip):
    d = {c.name: getattr(o, c.name) for c in o.__table__.columns if c.name not in skip}
    return {k: v.isoformat() + "Z" if isinstance(v, datetime) else v for k, v in d.items()}


def mod_or_404(lid):
    m = registry.get(lid)
    if not m:
        raise HTTPException(404, "Unknown league")
    return m


def team_map(s, lid=None):
    q = select(Team) if lid is None else select(Team).where(Team.league_id == lid)
    return {t.id: rowdict(t, "league_id", "meta") for t in s.scalars(q)}


_cache: dict = {}
_locks: dict = defaultdict(threading.Lock)


def cached(key, fn):
    """Recompute only after new data arrived for the league (the first item of the key)."""
    with session() as s:
        v = s.scalar(select(func.max(SourceSync.checked_at)).where(SourceSync.league_id == key[0], SourceSync.status == "ok"))
    with _locks[key]:  # several pages opening at once share one computation
        hit = _cache.get(key)
        if hit and hit[0] == v:
            return hit[1]
        out = fn()
        _cache[key] = (v, out)
        return out


def season_frame(lid):
    def build():
        df = read_games("player_games", lid)
        if df.empty:
            return df
        return df[df["played"]].sort_values("game_date", kind="stable")
    return cached((lid, "pg"), build)


def season_table(lid):
    """Season line for every player with a game this season."""
    def build():
        df, spec = season_frame(lid), mod_or_404(lid).spec
        if df.empty:
            return []
        df = df[df["season"] == df["season"].max()]
        return [{"player_id": pid, "games": int(len(d)), "stats": aggregate(spec.stats, d), "team_id": d["team_id"].iloc[-1]} for pid, d in df.groupby("player_id")]
    return cached((lid, "season"), build)


def team_table(lid):
    def build():
        t, spec = read_games("team_games", lid), mod_or_404(lid).spec
        if t.empty:
            return {}
        t = t[t["season"] == t["season"].max()]
        rows = {k: {**aggregate(spec.team_stats, d), "_games": int(len(d)), "_wins": int((d["score"] > d["allowed"]).sum()) if "score" in d else 0, "_losses": int((d["score"] < d["allowed"]).sum()) if "score" in d else 0}
                for k, d in t.groupby("team_id")}
        ranks = {}
        for sd in spec.team_stats:
            v = pd.Series({k: r.get(sd.key) for k, r in rows.items()}, dtype=float)
            ranks[sd.key] = v.rank(ascending=not sd.higher_better, method="min")
        return {k: {"games": r.pop("_games"), "wins": r.pop("_wins"), "losses": r.pop("_losses"), "stats": r,
                    "ranks": {x: clean(ranks[x][k]) for x in r}, "of": len(rows)} for k, r in rows.items()}
    return cached((lid, "teams"), build)


def game_out(g, teams, proj=None):
    d = rowdict(g)
    now = utcnow()
    # The feed can lag. A game that began and has no result is not "upcoming": say so.
    if g.status == "scheduled" and g.start_time and g.start_time < now:
        d["status"] = "awaiting"
    d["home"], d["away"] = teams.get(g.home_id), teams.get(g.away_id)
    if proj:
        d["projection"] = {k: proj.payload.get(k) for k in ("teams", "margin", "home_win", "score_stat", "margin_sd", "track_record")} if proj.payload.get("teams") else None
        d["skipped"] = proj.payload.get("skipped", [])
        d["freshness"] = proj.payload.get("freshness")
    return d


def pred_out(p, players, teams, outcome=None, event=None, full=False):
    e, mod = p.evidence, registry.get(p.league_id)
    m = mod.spec.market(p.market) if mod else None
    st = mod.spec.stat(p.market) if mod else None
    d = rowdict(p, "evidence")
    t, o = teams.get(p.team_id, {"abbr": "?", "name": "?"}), teams.get(p.opp_id, {"abbr": "?", "name": "?"})
    pl = players.get(p.player_id) or {"id": p.player_id, "name": "Unknown player"}
    d.update(player=pl, team=t, opponent=o, market_label=m.label if m else p.market, unit=m.unit if m else "", decimals=st.decimals if st else 1,
             averages=e["averages"], opp=e["opponent"], hits=e["hits"], season_hits=e.get("season_hits"), lean=e.get("lean"), expected_exposure=e["exposure"], is_home=e["is_home"],
             status="settled" if outcome else event.event if event else "pending" if p.game_start > utcnow() else "awaiting",
             outcome=rowdict(outcome) if outcome else None, event=rowdict(event) if event else None)
    x = explain(mod.spec, p, pl, t, o) if mod else None
    if x:
        d["headline"], d["need"], d["risks"] = x["headline"], x["need"], x["risk_summary"]
    if full:
        d["evidence"], d["explanation"] = e, x
    return d


def players_by_id(s, ids):
    ids = list(set(ids))
    out = {}
    for i in range(0, len(ids), 500):
        out |= {p.id: rowdict(p, "meta") for p in s.scalars(select(Player).where(Player.id.in_(ids[i:i + 500])))}
    return out


def open_predictions(s, lid=None):
    q = select(Prediction).where(Prediction.game_start > utcnow(), Prediction.id.not_in(select(PredictionEvent.prediction_id)),
                                 Prediction.league_id.in_(registry.enabled()))
    return q.where(Prediction.league_id == lid) if lid else q


# ---------------------------------------------------------------- leagues and dashboard

def league_status(s, lid):
    n = s.scalar(select(func.count()).select_from(PlayerGame).where(PlayerGame.league_id == lid))
    syncs = [rowdict(x) for x in s.scalars(select(SourceSync).where(SourceSync.league_id == lid))]
    core = [x for x in syncs if not x["dataset"].startswith("live")]
    st = eng.state.get(lid, {})
    if n:
        code = "partial" if any(x["status"] == "error" for x in core) else "live"
    elif st.get("step") not in (None, "idle", "error"):
        code = "loading"
    else:
        code = "incomplete"
    return {"status": code, "rows": n, "job": st or None, "last_updated": max((x["checked_at"] for x in core if x["status"] in ("ok", "unchanged")), default=None),
            "data_through": s.scalar(select(func.max(PlayerGame.game_date)).where(PlayerGame.league_id == lid)), "problems": [f"{x['dataset']}: {x['message']}" for x in syncs if x["status"] == "error"] + [x["message"] for x in syncs if x["dataset"] == "connection" and not n]}


@api.get("/leagues")
def leagues():
    with session() as s:
        out = []
        for l in s.scalars(select(League).order_by(League.created_at)):
            m = registry.get(l.id)
            out.append({"id": l.id, "sport": l.sport, "name": l.name, "kind": l.kind, "enabled": l.enabled, "source": m.source_name if m else None,
                        "spec": m.spec.model_dump() if m else None, "error": registry._errors.get(l.id), **league_status(s, l.id)})
        return {"leagues": out, "today": local_date(), "timezone": settings().display_timezone, "ai_narrative": bool(settings().anthropic_api_key and settings().anthropic_model)}


@api.get("/dashboard")
def dashboard(league: str):
    mod_or_404(league)
    today, tomorrow = local_date(), local_date(utcnow() + timedelta(days=1))
    with session() as s:
        teams = team_map(s, league)
        gp = {x.game_id: x for x in s.scalars(select(GameProjection).where(GameProjection.league_id == league))}
        end = local_date(utcnow() + timedelta(days=9))
        gs = list(s.scalars(select(Game).where(Game.league_id == league, Game.game_date >= today, Game.game_date <= end).order_by(Game.start_time)))
        last = s.scalar(select(func.max(Game.game_date)).where(Game.league_id == league, Game.status == "final"))
        recent = list(s.scalars(select(Game).where(Game.league_id == league, Game.status == "final").order_by(Game.start_time.desc()).limit(10)))
        nxt = s.scalar(select(func.min(Game.start_time)).where(Game.league_id == league, Game.status == "scheduled", Game.start_time > utcnow()))
        preds = list(s.scalars(open_predictions(s, league).where(Prediction.kind == "edge").order_by(Prediction.confidence.desc(), Prediction.probability.desc()).limit(40)))
        top, seen = [], set()
        for p in preds:  # one per player, so correlated calls do not fill the list
            if p.player_id not in seen:
                seen.add(p.player_id)
                top.append(p)
        pl = players_by_id(s, [p.player_id for p in top[:6]])
        inj = list(s.scalars(select(Injury).where(Injury.league_id == league)))
        n_open = s.scalar(select(func.count()).select_from(open_predictions(s, league).subquery()))
        out = {"today": [game_out(g, teams, gp.get(g.id)) for g in gs if g.game_date == today], "tomorrow": [game_out(g, teams, gp.get(g.id)) for g in gs if g.game_date == tomorrow],
               "upcoming": [game_out(g, teams, gp.get(g.id)) for g in gs if g.game_date > tomorrow][:24], "recent": [game_out(g, teams) for g in recent], "last_result_date": last,
               "next_game": nxt.isoformat() + "Z" if nxt else None, "top": [pred_out(p, pl, teams) for p in top[:6]], "open_predictions": n_open,
               "injuries": {k: sum(i.availability == k for i in inj) for k in ("out", "doubtful", "questionable")}, "freshness": eng.freshness_of(league), **league_status(s, league)}
    out["leaders"] = leaders(league)
    return out


def leaders(lid, n=5):
    spec, tab = mod_or_404(lid).spec, season_table(lid)
    if not tab:
        return []
    mx = max(r["games"] for r in tab)
    with session() as s:
        out = []
        for m in [m for m in spec.markets if m.calls][:6]:
            best = sorted((r for r in tab if r["games"] >= mx * 0.4 and r["stats"].get(m.key) is not None), key=lambda r: -r["stats"][m.key])[:n]
            ps = players_by_id(s, [b["player_id"] for b in best])
            tm = team_map(s, lid)
            out.append({"key": m.key, "label": m.label, "rows": [{"player": ps.get(b["player_id"]), "team": tm.get(b["team_id"]), "value": b["stats"][m.key]} for b in best]})
    return out


# ---------------------------------------------------------------- games

@api.get("/games")
def games(league: str, date_from: str | None = Query(None, pattern=r"^\d{4}-\d\d-\d\d$"), date_to: str | None = Query(None, pattern=r"^\d{4}-\d\d-\d\d$")):
    mod_or_404(league)
    a, b = date_from or local_date(), date_to or local_date(utcnow() + timedelta(days=7))
    with session() as s:
        teams, gp = team_map(s, league), {x.game_id: x for x in s.scalars(select(GameProjection).where(GameProjection.league_id == league))}
        gs = s.scalars(select(Game).where(Game.league_id == league, Game.game_date >= a, Game.game_date <= b).order_by(Game.start_time).limit(300))
        return [game_out(g, teams, gp.get(g.id)) for g in gs]


@api.get("/games/{gid}")
def game(gid: str):
    with session() as s:
        g = s.get(Game, gid)
        if not g:
            raise HTTPException(404, "Game not found")
        lid, teams = g.league_id, team_map(s, g.league_id)
        mod = mod_or_404(lid)
        out = game_out(g, teams, s.get(GameProjection, gid))
        pj = list(s.scalars(select(Projection).where(Projection.game_id == gid)))
        box = list(s.scalars(select(PlayerGame).where(PlayerGame.game_id == gid, PlayerGame.played)))
        ps = players_by_id(s, [x.player_id for x in pj] + [x.player_id for x in box])
        by = {}
        for x in pj:
            r = by.setdefault(x.player_id, {"player": ps.get(x.player_id), "team_id": x.team_id, "markets": {}})
            r["markets"][x.market] = {"mean": clean(x.mean), "p25": x.payload["range"]["p25"], "p75": x.payload["range"]["p75"], "season": x.payload["averages"]["season"]}
        out["projections"] = list(by.values())
        out["box"] = [{"player": ps.get(x.player_id), "team_id": x.team_id, "started": x.started, "stats": x.stats} for x in box]
        out["injuries"] = injury_rows(s, lid, [g.home_id, g.away_id])
        prs = list(s.scalars(select(Prediction).where(Prediction.game_id == gid, Prediction.id.not_in(select(PredictionEvent.prediction_id))).order_by(Prediction.confidence.desc()).limit(80)))
        oc = {o.prediction_id: o for o in s.scalars(select(Outcome).where(Outcome.prediction_id.in_([p.id for p in prs])))}
        out["predictions"] = [pred_out(p, players_by_id(s, [p.player_id]) if p.player_id not in ps else ps, teams, oc.get(p.id)) for p in prs]
        df = season_frame(lid)
        starts = {}
        if by and "started" in df and mod.spec.exposure == "min" and lid == "nba":
            for t in (g.home_id, g.away_id):
                mine = [r for r in by.values() if r["team_id"] == t]
                for r in mine:
                    r["starts5"] = int(df[df["player_id"] == r["player"]["id"]]["started"].tail(5).sum())
                starts[t] = [r["player"] | {"starts5": r["starts5"]} for r in sorted(mine, key=lambda r: (-r["starts5"], -(r["markets"].get("min", {}).get("mean") or 0)))[:5]]
        out["lineups"] = starts or None
    tt = team_table(lid)
    out["team_stats"] = {"home": tt.get(out["home_id"]), "away": tt.get(out["away_id"])}
    return out


# ---------------------------------------------------------------- players and teams

@api.get("/players")
def players(league: str, q: str = Query("", max_length=60), position: str = "", sort: str = "", limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    spec = mod_or_404(league).spec
    tab = {r["player_id"]: r for r in season_table(league)}
    with session() as s:
        qy = select(Player).where(Player.league_id == league)
        for w in q.split():
            qy = qy.where(Player.name.ilike(f"%{w.replace('%', '').replace('_', '')}%"))
        teams = team_map(s, league)
        rows = [{**rowdict(p, "meta"), "team": teams.get(p.team_id), "games": tab.get(p.id, {}).get("games", 0), "stats": tab.get(p.id, {}).get("stats", {})} for p in s.scalars(qy)]
    pos = sorted({r["position"] for r in rows if r["position"]})
    if position:
        rows = [r for r in rows if r["position"] == position]
    if not q:
        rows = [r for r in rows if r["games"]]
    key = sort if spec.stat(sort) else (spec.markets[0].key if spec.markets[0].calls else spec.markets[1].key)
    sd = spec.stat(key)
    mx = max((r["games"] for r in rows), default=0)
    # Rate stats need a real sample before a ranking means anything.
    few = lambda r: not q and sd.agg != "mean" and r["games"] < mx * 0.35  # noqa: E731
    val = lambda r: r["stats"].get(key)  # noqa: E731
    rows.sort(key=lambda r: (few(r), val(r) is None, -(val(r) or 0), r["name"]))
    return {"total": len(rows), "sort": key, "positions": pos, "rows": rows[offset:offset + limit]}


@api.get("/players/{pid}")
def player(pid: str):
    with session() as s:
        p = s.get(Player, pid)
        if not p:
            raise HTTPException(404, "Player not found")
        lid, spec, teams = p.league_id, mod_or_404(p.league_id).spec, team_map(s, p.league_id)
        inj, info = s.get(Injury, pid), rowdict(p)
        rows = list(s.scalars(select(PlayerGame).where(PlayerGame.player_id == pid).order_by(PlayerGame.game_date)))
        pj = list(s.scalars(select(Projection).where(Projection.player_id == pid)))
        gids = {x.game_id for x in pj}
        up = s.scalars(select(Game).where(Game.league_id == lid, Game.status == "scheduled", Game.start_time > utcnow(), or_(Game.home_id == p.team_id, Game.away_id == p.team_id)).order_by(Game.start_time)).first()
        nxt = game_out(s.get(Game, next(iter(gids))) if gids else up, teams, s.get(GameProjection, next(iter(gids)) if gids else up.id)) if gids or up else None
        ahead = [game_out(g, teams) for g in s.scalars(select(Game).where(Game.league_id == lid, Game.status == "scheduled", Game.start_time > utcnow(), or_(Game.home_id == p.team_id, Game.away_id == p.team_id)).order_by(Game.start_time).limit(5))] if p.team_id else []
        prs = list(s.scalars(open_predictions(s, lid).where(Prediction.player_id == pid).order_by(Prediction.confidence.desc())))
        preds = [pred_out(x, {pid: info}, teams) for x in prs]
    df = pd.DataFrame([{"season": r.season, "game_date": r.game_date, "game_id": r.game_id, "team_id": r.team_id, "opp_id": r.opp_id, "is_home": r.is_home, "started": r.started, "played": r.played, "note": r.note, **r.stats} for r in rows])
    out = {"player": {**info, "team": teams.get(p.team_id)}, "injury": rowdict(inj) if inj else None, "next_game": nxt, "upcoming": ahead, "predictions": preds, "league": lid,
           "skip_reason": next((x["reason"] for x in (nxt or {}).get("skipped", []) if x["player_id"] == pid), None),
           "projections": {x.market: {"mean": clean(x.mean), **{k: x.payload[k] for k in ("range", "line", "p_over", "ladder", "drivers", "opponent", "exposure")}} for x in pj}, "seasons": [], "windows": {}, "splits": {}, "opponents": [], "log": [], "missed": []}
    if df.empty:
        return out
    pl = df[df["played"]]
    cur = pl[pl["season"] == df["season"].max()]
    ag = lambda d: {"games": int(len(d)), "stats": aggregate(spec.stats, d)}  # noqa: E731
    out["seasons"] = [{"season": int(y), **ag(d)} for y, d in sorted(pl.groupby("season"), reverse=True)]
    out["windows"] = {**{f"l{w}": ag(pl.tail(w)) for w in spec.windows if len(pl) >= w}, "season": ag(cur)}
    out["splits"] = {"home": ag(cur[cur["is_home"]]), "away": ag(cur[~cur["is_home"]])}
    out["opponents"] = sorted(({"team": teams.get(o), "last": d["game_date"].max(), **ag(d)} for o, d in pl.groupby("opp_id")), key=lambda x: x["last"], reverse=True)
    keys = [x.key for x in spec.stats]
    # Per-game values for formula stats too, so the log can chart them.
    last = pl.tail(90)
    fm = per_game(spec.stats, last)
    for i, r in reversed(list(enumerate(last.to_dict("records")))):
        st = {k: clean(r.get(k)) for k in keys if k in r} | {k: v[i] for k, v in fm.items()}
        out["log"].append({"game_id": r["game_id"], "date": r["game_date"], "season": int(r["season"]), "home": bool(r["is_home"]), "opp": (teams.get(r["opp_id"]) or {}).get("abbr"), "started": clean(r["started"]), "stats": st})
    out["missed"] = [{"date": r["game_date"], "note": clean(r["note"])} for r in df[~df["played"]].tail(8).to_dict("records")[::-1]]
    return out


@api.get("/teams")
def teams_(league: str):
    mod_or_404(league)
    tab = team_table(league)
    with session() as s:
        return sorted(({**t, **tab[t["id"]]} for t in team_map(s, league).values() if t["id"] in tab), key=lambda x: (-(x["wins"] / max(1, x["games"])), x["name"]))


@api.get("/teams/{tid}")
def team(tid: str):
    with session() as s:
        t = s.get(Team, tid)
        if not t:
            raise HTTPException(404, "Team not found")
        lid, teams = t.league_id, team_map(s, t.league_id)
        gs = list(s.scalars(select(Game).where(or_(Game.home_id == tid, Game.away_id == tid), Game.season == select(func.max(Game.season)).where(Game.league_id == lid).scalar_subquery()).order_by(Game.start_time)))
        tg = {x.game_id: x.stats for x in s.scalars(select(TeamGame).where(TeamGame.team_id == tid))}
        roster = {p.id: rowdict(p, "meta") for p in s.scalars(select(Player).where(Player.team_id == tid, Player.active))}
        out = {"team": rowdict(t), "league": lid, "season": team_table(lid).get(tid), "injuries": injury_rows(s, lid, [tid]),
               "results": [{**game_out(g, teams), "team_stats": tg.get(g.id)} for g in gs if g.status == "final"][::-1], "upcoming": [game_out(g, teams) for g in gs if g.status == "scheduled" and g.start_time and g.start_time > utcnow()][:8]}
    out["roster"] = sorted(({**roster[r["player_id"]], "games": r["games"], "stats": r["stats"]} for r in season_table(lid) if r["player_id"] in roster), key=lambda r: -(r["stats"].get(mod_or_404(lid).spec.exposure) or 0))
    return out


def injury_rows(s, lid, team_ids=None):
    q = select(Injury, Player).join(Player, Player.id == Injury.player_id).where(Injury.league_id == lid)
    if team_ids:
        q = q.where(Player.team_id.in_(team_ids))
    return [{**rowdict(i), "player": rowdict(p, "meta"), "team_id": p.team_id} for i, p in s.execute(q)]


@api.get("/injuries")
def injuries(league: str):
    spec = mod_or_404(league).spec
    season = {r["player_id"]: r for r in season_table(league)}
    with session() as s:
        teams, rows = team_map(s, league), injury_rows(s, league)
        src = s.scalars(select(SourceSync).where(SourceSync.league_id == league, SourceSync.dataset.like("injur%"))).first()
        for r in rows:
            x = season.get(r["player_id"], {})
            r["team"], r["games"], r["role"] = teams.get(r["team_id"]), x.get("games", 0), (x.get("stats") or {}).get(spec.exposure)
        rows.sort(key=lambda r: ((r["team"] or {}).get("name", "~"), -(r["role"] or 0)))
        return {"rows": rows, "source": rowdict(src) if src else None, "exposure": spec.exposure}


# ---------------------------------------------------------------- predictions

@api.get("/predictions")
def predictions(league: str = "", market: str = "", game: str = "", kind: str = Query("edge", pattern="^(edge|floor|all)$"), min_confidence: int = Query(0, ge=0, le=100),
                sort: str = Query("confidence", pattern="^(confidence|probability|lean|start|market)$"), limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0)):
    with session() as s:
        q = open_predictions(s, league or None)
        base = list(s.scalars(q)) if kind == "all" else list(s.scalars(q.where(Prediction.kind == kind)))
        facets = sorted({(p.league_id, p.market) for p in base})
        gset = {}
        for p in base:
            gset.setdefault(p.game_id, p)
        rows = [p for p in base if (not market or p.market == market) and (not game or p.game_id == game) and p.confidence >= min_confidence]
        rows.sort(key={"confidence": lambda p: (-p.confidence, -p.probability), "probability": lambda p: (-p.probability, -p.confidence), "lean": lambda p: -(p.evidence.get("lean") or 0),
                       "start": lambda p: (p.game_start, -p.confidence), "market": lambda p: (p.league_id, p.market, -p.confidence)}[sort])
        page = rows[offset:offset + limit]
        pl, teams = players_by_id(s, [p.player_id for p in page]), team_map(s)
        gs = [g for g in s.scalars(select(Game).where(Game.id.in_(list(gset))).order_by(Game.start_time))]
        skipped = {}
        for g in s.scalars(select(GameProjection).where(GameProjection.league_id.in_([league] if league else registry.enabled()))):
            for x in g.payload.get("skipped", []):
                why = "Ruled out or doubtful" if "per report" in x["reason"] else "Too few games this season" if x["reason"].startswith("Only") else "Outside the expected rotation"
                skipped[why] = skipped.get(why, 0) + 1
        considered = s.scalar(select(func.count()).select_from(Projection).where(Projection.league_id.in_([league] if league else registry.enabled())))
        lab = lambda l, m: registry.get(l).spec.market(m).label if registry.get(l) and registry.get(l).spec.market(m) else m  # noqa: E731
        return {"total": len(rows), "rows": [pred_out(p, pl, teams) for p in page], "markets": [{"league": l, "key": m, "label": lab(l, m)} for l, m in facets],
                "games": [{"id": g.id, "league": g.league_id, "label": f"{teams[g.away_id]['abbr']} at {teams[g.home_id]['abbr']}", "start": g.start_time.isoformat() + "Z"} for g in gs], "considered": considered, "skipped": skipped}


@api.get("/predictions/{pid}")
def prediction(pid: int):
    with session() as s:
        p = s.get(Prediction, pid)
        if not p:
            raise HTTPException(404, "Prediction not found")
        ev = s.scalars(select(PredictionEvent).where(PredictionEvent.prediction_id == pid)).first()
        n = s.get(Narrative, pid)
        out = pred_out(p, players_by_id(s, [p.player_id]), team_map(s, p.league_id), s.get(Outcome, pid), ev, full=True)
        out["narrative"] = rowdict(n) if n else None
        return out


_nlock = threading.Lock()


@api.post("/predictions/{pid}/narrative")
def make_narrative(pid: int):
    with _nlock:  # never pay twice for the same text
        with session() as s:
            n = s.get(Narrative, pid)
            if n:
                return rowdict(n)
            p = s.get(Prediction, pid)
            if not p:
                raise HTTPException(404, "Prediction not found")
            x = explain(registry.get(p.league_id).spec, p, players_by_id(s, [p.player_id])[p.player_id], *(team_map(s, p.league_id)[t] for t in (p.team_id, p.opp_id)))
            evidence = p.evidence
        try:
            text, model = narrative.write(x, evidence)
        except narrative.NarrativeError as e:
            raise HTTPException(503, str(e))
        with session() as s:
            s.add(Narrative(prediction_id=pid, text=text, model=model))
        with session() as s:
            return rowdict(s.get(Narrative, pid))


@api.get("/probability")
def probability(game_id: str, player_id: str, market: str, line: float = Query(ge=0, le=2000)):
    """Chance of finishing above any line, for a player with a current projection."""
    with session() as s:
        p = s.get(Projection, (game_id, player_id, market))
        if not p:
            raise HTTPException(404, "No current projection for that player and category")
        mu, lid = p.payload["mu"], p.league_id
    art = eng.artifact(lid)
    if not art or market not in art["models"]:
        raise HTTPException(503, "The model is being retrained. Try again shortly.")
    f = art["models"][market]
    return {"line": line, "over": clean(float(f.p_over(mu, line))), "projection": clean(mu), "whole_number": float(line).is_integer()}


# ---------------------------------------------------------------- saved

def client(x_client_id: str = Header(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9-]+$")):
    return x_client_id


@api.get("/saved")
def saved(cid: str = Depends(client)):
    with session() as s:
        rows = s.execute(select(SavedPrediction, Prediction).join(Prediction, Prediction.id == SavedPrediction.prediction_id).where(SavedPrediction.client_id == cid).order_by(SavedPrediction.created_at.desc())).all()
        return history_rows(s, [p for _, p in rows])


@api.put("/saved/{pid}", status_code=204)
def save(pid: int, cid: str = Depends(client)):
    with session() as s:
        if not s.get(Prediction, pid):
            raise HTTPException(404, "Prediction not found")
        upsert(s, SavedPrediction, [dict(client_id=cid, prediction_id=pid, created_at=utcnow())])


@api.delete("/saved/{pid}", status_code=204)
def unsave(pid: int, cid: str = Depends(client)):
    with session() as s:
        x = s.get(SavedPrediction, (cid, pid))
        if x:
            s.delete(x)


# ---------------------------------------------------------------- history and models

def history_rows(s, prs):
    ids = [p.id for p in prs]
    oc = {o.prediction_id: o for o in s.scalars(select(Outcome).where(Outcome.prediction_id.in_(ids)))}
    ev = {e.prediction_id: e for e in s.scalars(select(PredictionEvent).where(PredictionEvent.prediction_id.in_(ids)))}
    pl, teams = players_by_id(s, [p.player_id for p in prs]), team_map(s)
    return [pred_out(p, pl, teams, oc.get(p.id), ev.get(p.id)) for p in prs]


@api.get("/history")
def history(league: str = "", market: str = "", status: str = Query("all", pattern="^(all|hit|miss|void|pending|superseded|withdrawn)$"), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with session() as s:
        q = select(Prediction).outerjoin(Outcome, Outcome.prediction_id == Prediction.id).outerjoin(PredictionEvent, PredictionEvent.prediction_id == Prediction.id)
        if league:
            q = q.where(Prediction.league_id == league)
        if market:
            q = q.where(Prediction.market == market)
        if status in ("hit", "miss", "void"):
            q = q.where(Outcome.result == status)
        elif status == "pending":
            q = q.where(Outcome.prediction_id.is_(None), PredictionEvent.id.is_(None))
        elif status in ("superseded", "withdrawn"):
            q = q.where(PredictionEvent.event == status)
        n = s.scalar(select(func.count()).select_from(q.subquery()))
        return {"total": n, "rows": history_rows(s, list(s.scalars(q.order_by(Prediction.created_at.desc(), Prediction.confidence.desc()).limit(limit).offset(offset))))}


@api.get("/history/summary")
def history_summary(league: str = ""):
    return tracking.summary(league or None)


@api.get("/models/{lid}")
def model_report(lid: str):
    spec = mod_or_404(lid).spec
    with session() as s:
        vs = list(s.scalars(select(ModelVersion).where(ModelVersion.league_id == lid).order_by(ModelVersion.id.desc()).limit(20)))
        if not vs:
            return {"version": None, "versions": []}
        m = vs[0].metrics
        return {"version": rowdict(vs[0], "metrics"), "games": m.get("games"), "note": spec.model_note,
                "markets": [{"key": x.key, "label": x.label, "unit": x.unit, "calls": x.calls, "paused": [k for k in ("edge", "floor") if paused(m["markets"].get(x.key, {}).get(k))], **m["markets"].get(x.key, {"insufficient": True, "rows": 0})} for x in spec.markets],
                "versions": [rowdict(v, "metrics") for v in vs]}


# ---------------------------------------------------------------- admin

def admin(x_admin_token: str = Header("")):
    if not secrets.compare_digest(x_admin_token.encode(), settings().admin_token.encode()):
        raise HTTPException(401, "Admin token missing or incorrect")


adm = APIRouter(prefix="/api/admin", dependencies=[Depends(admin)])


@api.get("/sources")
def sources():
    with session() as s:
        rows = [rowdict(x) for x in s.scalars(select(SourceSync).order_by(SourceSync.league_id, SourceSync.dataset))]
    return {"rows": rows, "jobs": eng.state, "refresh_minutes": settings().refresh_minutes, "live_minutes": settings().live_minutes, "scheduler": settings().enable_scheduler, "now": utcnow().isoformat() + "Z"}


@adm.get("/check", status_code=204)
def check():
    return None


@adm.post("/sync/{lid}", status_code=202)
def sync_now(lid: str, retrain: bool = False, force: bool = False):
    mod_or_404(lid)
    if eng.state.get(lid, {}).get("step") not in (None, "idle", "error"):
        raise HTTPException(409, "A refresh is already running for this league")
    start_job(lid, retrain, force)
    return {"started": True}


def start_job(lid, retrain=False, force=False):
    eng._set(lid, "Queued")

    def go():
        try:
            worker.refresh(lid, retrain=retrain, force=force)
        except Exception:
            pass  # logged and shown in the job state
    threading.Thread(target=go, daemon=True).start()


def begin(m, **k):
    """Load a new or edited league. One with no source has nothing to wait for, so it reports that at once."""
    if m.c.connector.type == "none":
        m.sync(Sync(m.spec.id))
    else:
        start_job(m.spec.id, **k)


class Toggle(BaseModel):
    enabled: bool


@adm.patch("/leagues/{lid}")
def toggle(lid: str, body: Toggle):
    with session() as s:
        l = s.get(League, lid)
        if not l:
            raise HTTPException(404, "Unknown league")
        l.enabled = body.enabled
    return {"id": lid, "enabled": body.enabled}


@adm.get("/templates")
def templates():
    from .sports.templates import TEMPLATES
    return TEMPLATES


@adm.get("/leagues/{lid}/config")
def league_config(lid: str):
    with session() as s:
        l = s.get(League, lid)
        if not l or not l.config:
            raise HTTPException(404, "This league has no editable definition")
        return l.config


def parse_config(body: dict):
    from .sports.declarative import DeclarativeModule, LeagueConfig
    try:
        return DeclarativeModule(LeagueConfig.model_validate(body))
    except ValidationError as e:
        raise HTTPException(422, [{"where": " › ".join(str(x) for x in i["loc"]), "problem": i["msg"].removeprefix("Value error, ")} for i in e.errors()])


@adm.post("/leagues", status_code=201)
def add_league(body: dict):
    m = parse_config(body)
    with session() as s:
        if s.get(League, m.spec.id):
            raise HTTPException(409, f"A league with the id “{m.spec.id}” already exists")
        s.add(League(id=m.spec.id, sport=m.spec.sport, name=m.spec.name, kind="custom", enabled=True, config=m.c.model_dump()))
    registry.put(m)
    begin(m)
    return {"id": m.spec.id, "connected": m.c.connector.type != "none"}


@adm.put("/leagues/{lid}")
def edit_league(lid: str, body: dict):
    m = parse_config({**body, "id": lid})
    with session() as s:
        l = s.get(League, lid)
        if not l or l.kind != "custom":
            raise HTTPException(404, "Only added leagues can be edited here")
        l.sport, l.name, l.config = m.spec.sport, m.spec.name, m.c.model_dump()
    registry.put(m)
    begin(m, retrain=True, force=True)
    return {"id": lid}


@adm.delete("/leagues/{lid}", status_code=204)
def delete_league(lid: str):
    with session() as s:
        l = s.get(League, lid)
        if not l or l.kind != "custom":
            raise HTTPException(404, "Only added leagues can be removed")
        if s.scalar(select(func.count()).select_from(Prediction).where(Prediction.league_id == lid)):
            raise HTTPException(409, "This league has recorded predictions, and history is never deleted. Turn the league off instead.")
        for t in (PlayerGame, TeamGame, Projection, GameProjection, Injury, SourceSync, ModelVersion, Game, Player, Team):
            s.query(t).filter(t.league_id == lid).delete()
        s.delete(l)
    registry.drop(lid)


class Probe(BaseModel):
    url: str = Field(max_length=400)
    season: int = Field(ge=1990, le=2100)


@adm.post("/probe")
def probe(body: Probe):
    """Read a data file and show its columns so they can be mapped."""
    from .sports.declarative import fill, read_table
    url = fill(body.url, body.season)
    try:
        f = fetch(url, max_age=600)
        d = read_table(f.path, url)
    except FetchError as e:
        raise HTTPException(400, f"{e} ({url})")
    except Exception as e:
        raise HTTPException(400, f"The file was downloaded but could not be read as a table: {type(e).__name__}")
    cols = []
    for c in d.columns[:300]:
        v = d[c].dropna()
        cols.append({"name": str(c), "type": "number" if pd.api.types.is_numeric_dtype(d[c]) else "text", "filled": round(float(d[c].notna().mean()), 3), "sample": [str(x)[:40] for x in v.drop_duplicates().head(4)] if len(v) and not isinstance(v.iloc[0], (list, dict, np.ndarray)) else []})
    return {"url": url, "rows": int(len(d)), "columns": cols, "updated": f.updated.isoformat() + "Z" if f.updated else None}


@api.get("/health")
def health():
    with session() as s:
        s.scalar(select(1))
    return {"ok": True}


@api.get("/session")
def session_state():
    return {"login": bool(settings().site_password)}


app.include_router(api)
app.include_router(adm)
app.include_router(odds_api.router)
app.include_router(odds_api.admin_router, dependencies=[Depends(admin)])
DIST = ROOT / "frontend" / "dist"


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found")
    f = (DIST / path).resolve()
    if path and f.is_file() and f.is_relative_to(DIST.resolve()):
        return FileResponse(f)
    if (DIST / "index.html").exists():
        return FileResponse(DIST / "index.html")
    return JSONResponse({"detail": "Interface not built. Run: cd frontend && npm install && npm run build"}, 503)
