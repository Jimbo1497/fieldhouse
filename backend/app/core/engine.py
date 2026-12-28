"""Runs one league: refresh → settle → train → project → predict. The steps are the same for every sport."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import joblib
import numpy as np
import pandas as pd
from scipy.stats import norm
from sqlalchemy import delete, exists, func, select

from threadpoolctl import threadpool_limits

from ..config import settings
from ..db import session, upsert, utcnow
from ..models import (Game, GameProjection, ModelVersion, Outcome, PlayerGame, Prediction, PredictionEvent,
                      Projection, SourceSync, TeamGame)
from . import registry
from .modeling import GROUPS, _floor_pick, edge_call, fit_market, paused
from .module import Prepared, SportModule, Sync, clean
from .ratings import Ratings, backtest_margin

log = logging.getLogger("fieldhouse.engine")
_lock = threading.Lock()
state: dict[str, dict] = {}  # what each league is doing right now, for the admin page


listener = None  # the worker process forwards each change to the server


def _set(lid, step, **kw):
    state[lid] = {"step": step, "at": utcnow().isoformat() + "Z", **kw}
    if listener:
        listener(state[lid])


# ---------------------------------------------------------------- training

def train(mod: SportModule, p: Prepared) -> dict:
    lid, models, metrics = mod.spec.id, {}, {}

    def one(m):
        feats, recent = mod.market_features(m), f"{m.key}_e10"
        # Only the columns this category reads: a full-width copy for each category needs over a gigabyte in a big league.
        cols = dict.fromkeys([m.key, f"{m.key}_base", recent, "season", "game_date", "ts", *(f.col for f in feats), *(f.neutral for f in feats if isinstance(f.neutral, str))])
        d = p.hist.loc[mod.eligible(m, p.hist) & p.hist[m.key].notna(), [c for c in cols if c in p.hist]]
        with threadpool_limits(1):  # three categories at once, one core each; more threads than cores is far slower
            return m, len(d), fit_market(d, m.key, feats, m.milestones, recent, m.over_only) if len(d) else None

    with ThreadPoolExecutor(max(1, settings().train_threads)) as ex:
        done = list(ex.map(one, mod.spec.markets))
    for m, n, fit in done:
        if fit:
            models[m.key], metrics[m.key] = fit, fit.metrics
        else:
            metrics[m.key] = {"insufficient": True, "rows": n}
        log.info("%s %-16s n=%d %s", lid, m.key, n, "" if not fit else
                 f"mae {fit.metrics['mae']:.2f} vs {fit.metrics['mae_season_avg']:.2f}")
    t = p.team_hist
    rating = None
    if mod.score_stat in t and len(t) > 100:
        cur = t[t["season"] == t["season"].max()]
        start = cur["ts"].min() + (cur["ts"].max() - cur["ts"].min()) * 0.2
        rating = backtest_margin(t, mod.score_stat, mod.rating_half_life, mod.rating_ridge, start)
    through = str(p.hist["game_date"].max())
    with session() as s:
        for v in s.scalars(select(ModelVersion).where(ModelVersion.league_id == lid, ModelVersion.active)):
            v.active = False
        mv = ModelVersion(league_id=lid, trained_through=through, metrics={"markets": metrics, "games": rating})
        s.add(mv)
        s.flush()
        vid = mv.id
    art = {"version": vid, "models": models, "rating": rating, "at": time.time(), "through": through, "markets": sorted(m.key for m in mod.spec.markets)}
    d = settings().data_dir / "models"
    d.mkdir(exist_ok=True)
    joblib.dump(art, d / f"{lid}.joblib")
    return art


def artifact(lid):
    f = settings().data_dir / "models" / f"{lid}.joblib"
    if not f.exists():
        return None
    try:
        art = joblib.load(f)
        with session() as s:  # a model file left over from another database has no record here, so it cannot be cited
            v = s.get(ModelVersion, art["version"])
            return art if v and v.league_id == lid else None
    except Exception:  # written by an older code version: retrain
        log.warning("model file for %s could not be read; it will be retrained", lid)
        return None


# ---------------------------------------------------------------- evidence

def _opponent_table(p: Prepared, key: str) -> pd.DataFrame:
    """Raw amount each team has allowed per game to each position group this season, with rank (1 = allows most)."""
    d = p.hist[p.hist["season"] == p.hist["season"].max()]
    g = d.groupby(["opp_id", "pos", "game_id"])[key].sum().groupby(["opp_id", "pos"]).agg(["mean", "size"]).reset_index()
    g["rank"] = g.groupby("pos")["mean"].rank(ascending=False, method="min").astype(int)
    g["of"] = g.groupby("pos")["mean"].transform("size")
    g["league"] = g.groupby("pos")["mean"].transform("mean")
    return g.set_index(["opp_id", "pos"])


def _hits(v: np.ndarray, line: float, windows):
    out = {}
    for w in windows:
        x = v[-w:]
        if len(x) >= w:
            out[f"l{w}"] = [int((x > line).sum()), len(x)]
    return out


def confidence(kind, prob, lean, n, metric, cv, certainty) -> tuple[int, list[dict]]:
    """0–100, built from five visible parts. It says how much to trust the probability, not how big it is alone."""
    k = metric.get(kind) or {}
    gap = abs(k["hit_rate"] - k["expected"]) if k.get("hit_rate") is not None and k["n"] >= 40 else 0.08
    parts = [
        # For an edge, what counts is the move away from the player's norm, not a line that was lopsided to begin with.
        ("Signal strength", 35, 0.5 * (prob - 0.55) / 0.20 + 0.5 * lean / 0.20 if kind == "edge" else (prob - 0.75) / 0.20),
        ("Sample size", 15, n / 40),
        ("Model track record in this category", 20, 1 - gap / 0.10),
        ("Role stability", 15, 1 - cv / 0.6),
        ("Data certainty", 15, certainty),
    ]
    rows = [{"label": a, "max": b, "score": round(b * float(np.clip(c, 0, 1)), 1)} for a, b, c in parts]
    return int(round(sum(r["score"] for r in rows))), rows


def build_evidence(mod, p, art, m, fit, row, mu, pre, drv, opp_tab, ph, exposure_mu, game_ctx, freshness):
    spec, ph = mod.spec, ph[ph[m.key].notna()]
    v = ph[m.key].to_numpy(float)
    cur = ph[ph["season"] == row.season]
    line, p_over, p_neutral = pre["line"], pre["over"], pre["neutral"]
    ex = ph[m.exposure].to_numpy(float) if m.exposure in ph else np.array([])
    ex10 = ex[-10:][~np.isnan(ex[-10:])]
    cv = float(np.std(ex10) / np.mean(ex10)) if len(ex10) >= 3 and np.mean(ex10) > 0 else 0.5
    inj = p.injuries.get(row.player_id)
    absent = []
    unit, who = p.absent.get(m.exposure) or p.absent.get("") or ("", {})
    for pid, delta in sorted([z for z in who.get((row.game_id, row.team_id), []) if z[0] != row.player_id], key=lambda x: -abs(x[1]))[:6]:
        i = p.injuries.get(pid)
        absent.append({"player_id": pid, "name": p.players[pid]["name"], "delta": round(delta, 1),
                       "status": i["status"] if i else ("Returning" if delta < 0 else "Not in the expected rotation" if p.players[pid]["team_id"] == row.team_id else "No longer with the team"),
                       "injury": i["injury"] if i else None})
    questionable = [p.players[x]["name"] for x, i in p.injuries.items()
                    if i["availability"] == "questionable" and p.players.get(x, {}).get("team_id") == row.team_id
                    and x != row.player_id]
    o = opp_tab.loc[(row.opp_id, row.pos)] if (row.opp_id, row.pos) in opp_tab.index else None
    vs = ph[ph["opp_id"] == row.opp_id]
    mean_of = lambda d: clean(d[m.key].mean()) if len(d) else None  # noqa: E731
    abbr = lambda t: p.teams.get(t, {}).get("abbr", "?")  # noqa: E731
    certainty = 1.0
    if inj and inj["availability"] == "questionable":
        certainty -= 0.6
    if questionable:
        certainty -= 0.15
    if any(a["delta"] < 0 and p.injuries.get(a["player_id"], {}).get("availability") == "questionable" for a in absent):
        certainty -= 0.35
    if freshness["unreported_games"]:
        certainty -= 0.25
    if not freshness["injuries_known"]:
        certainty -= 0.3
    prev = ph[ph["season"] == row.season - 1]
    return {
        "projection": clean(mu), "range": pre["range"], "line": line, "p_over": clean(p_over), "p_neutral": clean(p_neutral),
        "ladder": [{"line": x - 0.5, "at_least": x, "p": clean(q)} for x, q in zip(m.milestones, pre["ladder"])],
        "averages": {"season": mean_of(cur), "previous_season": mean_of(prev),
                     **{f"l{w}": mean_of(ph.tail(w)) if len(ph) >= w else None for w in spec.windows}},
        "blend": clean(row[f"{m.key}_base"]),
        "games": {"season": int(len(cur)), "career": int(len(ph))},
        "splits": {"home": mean_of(cur[cur["is_home"]]), "away": mean_of(cur[~cur["is_home"]]),
                   "home_n": int(cur["is_home"].sum()), "away_n": int((~cur["is_home"]).sum())},
        "vs_opponent": {"n": int(len(vs)), "avg": mean_of(vs), "last": [
            {"date": r.game_date, "value": clean(getattr(r, m.key))} for r in vs.tail(5).itertuples()]},
        "recent": [{"date": r.game_date, "opp": abbr(r.opp_id), "home": bool(r.is_home), "value": clean(getattr(r, m.key)),
                    "exposure": clean(getattr(r, m.exposure))} for r in ph.tail(20).itertuples()],
        "exposure": {"stat": m.exposure, "label": spec.stat(m.exposure).label, "expected": clean(exposure_mu),
                     "season": clean(cur[m.exposure].mean()) if len(cur) else None,
                     "l5": clean(ph[m.exposure].tail(5).mean()), "l10": clean(ph[m.exposure].tail(10).mean()),
                     "cv": round(cv, 3)},
        "opponent": {"factor": clean(row.get(f"{m.key}_opp", 1.0)), "group": spec.position_labels.get(row.pos, row.pos),
                     **({"allowed": clean(o["mean"]), "league": clean(o["league"]), "rank": int(o["rank"]),
                         "of": int(o["of"]), "games": int(o["size"])} if o is not None else {})},
        "drivers": {"start": clean(drv["start"]), "steps": [
            {"key": g, "label": GROUPS[g], "delta": clean(drv[g])} for g in GROUPS if g in drv]},
        "absences": absent, "absence_unit": unit, "questionable": questionable[:6],
        "injury": {k: inj[k] for k in ("status", "availability", "injury", "comment", "as_of")} if inj else None,
        "rest_days": clean(row.get("rest")), "is_home": bool(row.is_home), "game": game_ctx,
        "extra": mod.extra_evidence(p, row, m, ph), "limitations": mod.limitations(m),
        "track_record": {k: fit.metrics[k] for k in ("test_rows", "test_from", "test_to", "mae", "mae_season_avg",
                                                     "calibration_error", "edge", "floor")},
        "freshness": freshness, "cv": round(cv, 3), "certainty": round(max(certainty, 0), 2),
        "hits": _hits(v, line, spec.windows),
    }, line, p_over, p_neutral


# ---------------------------------------------------------------- projections and predictions

def _game_projections(mod, p, art) -> dict[str, dict]:
    t, out = p.team_hist, {}
    if t.empty or not p.games or not art.get("rating"):
        return out
    fits = {}
    for c in dict.fromkeys([mod.score_stat, *mod.team_projections]):
        if c in t and t[c].notna().sum() > 60:
            fits[c] = Ratings(mod.rating_half_life, mod.rating_ridge).fit(t, c)
    sd = art["rating"]["sd"]
    for gid, g in p.games.items():
        side = {}
        for who, a, b, h in (("home", g["home_id"], g["away_id"], True), ("away", g["away_id"], g["home_id"], False)):
            side[who] = {c: clean(r.predict(a, b, h, bool((g["meta"] or {}).get("neutral")))) for c, r in fits.items()}
        margin = side["home"].get(mod.score_stat, 0) - side["away"].get(mod.score_stat, 0)
        out[gid] = {"teams": side, "margin": clean(margin), "home_win": clean(float(norm.cdf(margin / sd))),
                    "score_stat": mod.score_stat, "margin_sd": clean(sd), "track_record": art["rating"]}
    return out


def freshness_of(lid) -> dict:
    now = utcnow()
    with session() as s:
        through = s.scalar(select(func.max(PlayerGame.game_date)).where(PlayerGame.league_id == lid, PlayerGame.played))
        # Started more than four hours ago and still without player statistics: the source has not caught up. A final
        # score from the live feed does not count, because the averages need the box score.
        late = s.scalar(select(func.count()).select_from(Game).where(
            Game.league_id == lid, Game.status != "postponed", ~exists().where(PlayerGame.game_id == Game.id),
            Game.start_time < now - timedelta(hours=4), Game.game_date >= (through or "9999")))
        inj = s.scalars(select(SourceSync).where(SourceSync.league_id == lid, SourceSync.dataset.like("injur%"),
                                                 SourceSync.status.in_(("ok", "unchanged")))).all()
        rep = max((i.data_through or "" for i in inj), default="")
    return {"data_through": through, "unreported_games": int(late or 0), "injuries_known": bool(inj),
            "injury_report": rep or None}


def project(mod: SportModule, p: Prepared, art: dict) -> dict:
    lid, fresh = mod.spec.id, freshness_of(mod.spec.id)
    games = _game_projections(mod, p, art)
    up, calls, proj_rows = p.up.reset_index(drop=True), [], []
    hist_by = {k: d for k, d in p.hist[p.hist["player_id"].isin(set(up["player_id"]))].groupby("player_id")}
    mus = {}
    for key, fit in art["models"].items():
        m = mod.spec.market(key)
        if m is None or up.empty:
            continue
        ok = mod.eligible(m, up) & (up[f"{key}_base"] >= m.min_average)
        d = up[ok]
        if len(d):
            mus[key] = (d, pd.Series(fit.mean.predict(d), index=d.index), fit.mean.drivers(d))
    few = {}
    for key, (d, mu, drv) in mus.items():
        m, fit, tab = mod.spec.market(key), art["models"][key], _opponent_table(p, key)
        ex_mu = mus[m.exposure][1] if m.exposure in mus else pd.Series(dtype=float)
        # Distribution maths for the whole market at once; one player at a time is far slower.
        M, B = mu.to_numpy(), d[f"{key}_base"].to_numpy(float)
        L = fit.dist.fair_line(B)
        qn = {f"p{q}": fit.dist.quantile(M, q / 100) for q in (10, 25, 50, 75, 90)}
        lad = np.array([fit.p_over(M, x - 0.5) for x in m.milestones])
        ov, nt = fit.p_edge(M, L), fit.p_edge(B, L)
        FL, FP = _floor_pick(lambda z: fit.p_over(M, z), M, m.milestones)
        for j, (i, row) in enumerate(d.iterrows()):
            ph = hist_by[row.player_id]
            pre = {"line": float(L[j]), "over": float(ov[j]), "neutral": float(nt[j]), "ladder": lad[:, j],
                   "range": {k: float(v[j]) for k, v in qn.items()}}
            g = games.get(row.game_id, {})
            ctx = {"win": None, "score": None}
            if g:
                w = "home" if row.is_home else "away"
                ctx = {"win": clean(g["home_win"] if row.is_home else 1 - g["home_win"]),
                       "score": g["teams"][w].get(mod.score_stat),
                       "opp_score": g["teams"]["away" if row.is_home else "home"].get(mod.score_stat)}
            ev, line, po, pn = build_evidence(mod, p, art, m, fit, row, float(mu[i]), pre, drv.loc[i], tab, ph,
                                              float(ex_mu[i]) if i in ex_mu.index else None, ctx, fresh)
            proj_rows.append(dict(game_id=row.game_id, player_id=row.player_id, market=key, league_id=lid,
                                  team_id=row.team_id, mean=float(mu[i]), created_at=utcnow(),
                                  payload={**{k: ev[k] for k in ("range", "line", "p_over", "p_neutral", "ladder", "averages",
                                                                 "exposure", "opponent", "drivers", "injury", "absences", "absence_unit",
                                                                 "questionable", "extra", "limitations", "freshness", "cv", "certainty", "games")},
                                           "mu": float(mu[i]), "version": art["version"]}))
            if not m.calls:
                continue
            if ev["games"]["season"] < mod.spec.min_games:
                few[(row.game_id, row.player_id)] = ev["games"]["season"]
                continue
            certain, n = ev["certainty"], ev["games"]["career"]
            v = ph[key].dropna().to_numpy(float)
            side, prob, lean = ("over", po, po - pn) if po >= 0.5 else ("under", 1 - po, pn - po)
            if edge_call(po, pn, m.over_only) and not paused(fit.metrics.get("edge")):
                calls.append((row, m, "edge", side, line, float(mu[i]), prob, lean, ev, n, certain, v))
            if not np.isnan(FL[j]) and not paused(fit.metrics.get("floor")):
                calls.append((row, m, "floor", "over", float(FL[j]), float(mu[i]), float(FP[j]), None, ev, n, certain, v))
    rows = []
    for row, m, kind, side, line, mu_, prob, lean, ev, n, certain, v in calls:
        score, parts = confidence(kind, prob, lean, n, art["models"][m.key].metrics, ev["cv"], certain)
        ev = {**ev, "line": line, "side": side, "kind": kind, "lean": clean(lean),
              "hits": _hits(v, line, mod.spec.windows), "confidence": parts,
              "season_hits": [int((v[-ev["games"]["season"]:] > line).sum()), ev["games"]["season"]]}
        rows.append(dict(league_id=lid, game_id=row.game_id, player_id=row.player_id, team_id=row.team_id,
                         opp_id=row.opp_id, market=m.key, kind=kind, side=side, line=line, projection=round(mu_, 3),
                         probability=round(prob, 4), confidence=score, evidence=ev, model_version=art["version"],
                         game_start=p.games[row.game_id]["start_time"]))
    for (gid, pid), n in few.items():
        p.skipped.append({"game_id": gid, "team_id": p.players[pid]["team_id"], "player_id": pid,
                          "name": p.players[pid]["name"],
                          "reason": f"Only {n} games this season; {mod.spec.min_games} needed before a call is made"})
    with session() as s:
        s.execute(delete(Projection).where(Projection.league_id == lid))
        s.execute(delete(GameProjection).where(GameProjection.league_id == lid))
        upsert(s, Projection, proj_rows, 200)
        upsert(s, GameProjection, [dict(
            game_id=g, league_id=lid, created_at=utcnow(),
            payload={**games.get(g, {}), "freshness": fresh,
                     "skipped": [x for x in p.skipped if x["game_id"] == g]}) for g in p.games])
    return publish(lid, rows, set(p.games), p)


def publish(lid: str, rows: list[dict], game_ids: set, p: Prepared | None = None) -> dict:
    """Append new predictions. A changed view adds a row and marks the old one superseded; nothing is edited."""
    now, new, kept, gone = utcnow(), 0, 0, 0
    with session() as s:
        closed = select(PredictionEvent.prediction_id)
        cur = {(x.game_id, x.player_id, x.market, x.kind): x for x in s.scalars(select(Prediction).where(
            Prediction.league_id == lid, Prediction.game_start > now, Prediction.id.not_in(closed)))}
        for r in rows:
            if r["game_start"] <= now:
                continue  # never predict a game that has begun
            old = cur.pop((r["game_id"], r["player_id"], r["market"], r["kind"]), None)
            if old and old.side == r["side"] and old.line == r["line"] and abs(old.probability - r["probability"]) < 0.02:
                kept += 1
                continue
            s.add(Prediction(**r))
            new += 1
            if old:
                s.add(PredictionEvent(prediction_id=old.id, event="superseded",
                                      reason="New data changed the line, side or probability before the game"))
        for old in cur.values():
            i = p.injuries.get(old.player_id) if p else None
            why = f"Player now listed {i['status']}" if i and i["availability"] in ("out", "doubtful") \
                else "New data no longer supports this call"
            s.add(PredictionEvent(prediction_id=old.id, event="withdrawn", reason=why))
            gone += 1
    return {"new": new, "unchanged": kept, "withdrawn": gone}


def settle(lid: str) -> int:
    """Grade finished games once. Results go to `outcomes`; the prediction row stays as it was."""
    with session() as s:
        open_ = s.execute(select(Prediction, Game).join(Game, Game.id == Prediction.game_id).where(
            Prediction.league_id == lid, Game.status == "final",
            Prediction.id.not_in(select(Outcome.prediction_id)),
            Prediction.id.not_in(select(PredictionEvent.prediction_id)))).all()
        n = 0
        for pr, g in open_:
            pg = s.get(PlayerGame, (pr.game_id, pr.player_id))
            if pg is None or not pg.played:
                boxed = s.scalar(select(func.count()).select_from(TeamGame).where(TeamGame.game_id == g.id)) \
                    and s.scalar(select(func.count()).select_from(PlayerGame).where(PlayerGame.game_id == g.id))
                if not boxed:
                    continue  # the score is known but the box score is not published yet
                s.add(Outcome(prediction_id=pr.id, result="void", actual=None, note="Player did not play"))
            else:
                a = pg.stats.get(pr.market)
                if a is None:
                    continue
                hit = a > pr.line if pr.side == "over" else a < pr.line
                s.add(Outcome(prediction_id=pr.id, result="hit" if hit else "miss", actual=a))
            n += 1
        return n


# ---------------------------------------------------------------- orchestration

def run(lid: str, *, sync=True, force=False, retrain=False) -> dict:
    mod = registry.get(lid)
    if not mod:
        raise KeyError(lid)
    with _lock:  # one league at a time keeps memory flat and respects source rate limits
        t0 = time.time()
        try:
            changed = True
            if sync:
                _set(lid, "Refreshing data")
                ctx = Sync(lid, force or mod.missing_stats())
                mod.sync(ctx)
                changed = ctx.changed
            _set(lid, "Settling finished games")
            settled = settle(lid)
            from ..odds import track
            track.settle(lid)
            _set(lid, "Building features")
            p = mod.prepare()
            if p is None:
                _set(lid, "idle", note="No game data stored yet")
                return {"ok": False, "reason": "No game data stored yet"}
            art = artifact(lid)
            age = time.time() - art["at"] if art else 1e9
            keys = {m.key for m in mod.spec.markets}
            if retrain or not art or art.get("markets") != sorted(keys) or (changed and age > 20 * 3600):
                _set(lid, "Training models")
                art = train(mod, p)
            _set(lid, "Projecting games")
            r = project(mod, p, art)
            out = {"ok": True, "settled": settled, **r, "seconds": round(time.time() - t0, 1)}
            _set(lid, "idle", last=out)
            return out
        except Exception as e:
            log.exception("run failed for %s", lid)
            _set(lid, "error", note=f"{type(e).__name__}: {e}"[:300])
            raise
