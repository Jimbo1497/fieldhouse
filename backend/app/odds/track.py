"""Holds the model to account against real sportsbook lines: results, calibration and closing-line value."""
from collections import defaultdict
from datetime import timedelta

import numpy as np
from sqlalchemy import func, select

from ..core import registry
from ..core.modeling import _bins
from ..core.module import clean, local_date
from ..db import session, utcnow
from ..models import Game, OddsCurrent, PlayerGame, PropRecord, PropResult, TeamGame
from .markets import LEAGUES
from .maths import decimal, fair
from .providers import PROVIDERS

CLOSE_WITHIN = timedelta(minutes=60)


def settle(lid: str) -> int:
    """Grade finished games once, next to the last line seen before the start."""
    with session() as s:
        todo = s.execute(select(PropRecord, Game).join(Game, Game.id == PropRecord.game_id).where(
            PropRecord.league_id == lid, Game.status == "final", PropRecord.id.not_in(select(PropResult.record_id)))).all()
        n = 0
        for r, g in todo:
            pg = s.get(PlayerGame, (r.game_id, r.player_id))
            if pg is None or not pg.played:
                if not (s.scalar(select(func.count()).select_from(TeamGame).where(TeamGame.game_id == g.id)) and s.scalar(select(func.count()).select_from(PlayerGame).where(PlayerGame.game_id == g.id))):
                    continue  # the box score is not published yet
                res, a = "void", None
            else:
                a = pg.stats.get(r.market)
                if a is None:
                    continue
                res = "push" if a == r.line else "win" if (a > r.line) == (r.side == "over") else "loss"
            s.add(PropResult(record_id=r.id, result=res, actual=a, **closing(r, s.get(OddsCurrent, r.quote_key), g.start_time or r.game_start)))
            n += 1
        return n


def closing(r: PropRecord, c: OddsCurrent | None, start) -> dict:
    """Only a line confirmed within the last hour before the start may be called the closing line."""
    if not c or not c.available or c.seen_at > start or c.seen_at < start - CLOSE_WITHIN:
        return {}
    out = dict(close_line=c.line, close_over=c.over, close_under=c.under, close_seen_at=c.seen_at)
    f = fair(c.over, c.under)
    if c.line == r.line:
        if f:
            out["close_prob"] = f[0] if r.side == "over" else 1 - f[0]
            out["clv"] = out["close_prob"] * decimal(r.price) - 1
            out["beat_close"] = out["clv"] > 0
    else:
        out["beat_close"] = (c.line > r.line) == (r.side == "over")  # the market moved toward our side
    return out


def live_record() -> dict:
    """Per category: how the model's side did against sportsbook lines, using every tracked prop, not only the picks."""
    with session() as s:
        rows = s.execute(select(PropRecord.league_id, PropRecord.market, PropRecord.p_model, PropRecord.p_push, PropResult.result).join(PropResult, PropResult.record_id == PropRecord.id).where(
            PropRecord.stage == "tracked", PropResult.result.in_(("win", "loss")))).all()
    d = defaultdict(list)
    for lid, m, p, push, res in rows:
        d[lid, m].append((p / max(1e-9, 1 - push), res == "win"))
    return {k: {"n": len(v), "expected": float(np.mean([a for a, _ in v])), "hit_rate": float(np.mean([b for _, b in v]))} for k, v in d.items()}


def _sum(rows: list[dict]) -> dict:
    p, h = np.array([r["p"] for r in rows]), np.array([r["win"] for r in rows], float)
    fair_ = [(r["fair"], r["win"], r["p"]) for r in rows if r["fair"] is not None]
    clv, beat = [r["clv"] for r in rows if r["clv"] is not None], [r["beat"] for r in rows if r["beat"] is not None]
    ret = np.array([r["ret"] for r in rows])
    return {"n": len(rows), "wins": int(h.sum()), "hit_rate": float(h.mean()), "expected": float(p.mean()), "brier": float(np.mean((p - h) ** 2)),
            "brier_model": float(np.mean([(m - w) ** 2 for _, w, m in fair_])) if fair_ else None, "brier_market": float(np.mean([(f - w) ** 2 for f, w, _ in fair_])) if fair_ else None,
            "return": float(ret.mean()), "return_error": float(ret.std(ddof=1) / np.sqrt(len(ret))) if len(ret) > 1 else None,
            "mae": float(np.mean([r["err"] for r in rows])), "line_mae": float(np.mean([r["line_err"] for r in rows])),
            "clv": float(np.mean(clv)) if clv else None, "clv_n": len(clv), "beat_close": float(np.mean(beat)) if beat else None, "beat_n": len(beat)}


def label(lid, m):
    x = LEAGUES[lid].market(m) if lid in LEAGUES else None
    sp = registry.get(lid)
    y = sp.spec.market(m) if sp else None
    return x.label if x else y.label if y else m


def summary(stage: str, league: str = "") -> dict:
    with session() as s:
        q = select(PropRecord, PropResult).outerjoin(PropResult, PropResult.record_id == PropRecord.id).where(PropRecord.stage == stage)
        data = s.execute(q.where(PropRecord.league_id == league) if league else q).all()
    now = utcnow()
    c = {"recorded": len(data), "open": sum(o is None and r.game_start > now for r, o in data), "awaiting": sum(o is None and r.game_start <= now for r, o in data),
         "void": sum(o is not None and o.result == "void" for _, o in data), "push": sum(o is not None and o.result == "push" for _, o in data)}
    rows = [dict(league=r.league_id, market=r.market, p=r.p_model / max(1e-9, 1 - r.p_push), fair=r.p_fair, win=o.result == "win", ret=decimal(r.price) - 1 if o.result == "win" else -1.0,
                 err=abs(o.actual - r.projection), line_err=abs(o.actual - r.line), clv=o.clv, beat=o.beat_close, date=local_date(r.game_start)) for r, o in data if o is not None and o.result in ("win", "loss")]
    out = {"counts": c, "overall": None, "by_market": [], "calibration": []}
    if rows:
        by = defaultdict(list)
        for r in rows:
            by[r["league"], r["market"]].append(r)
        p, h = np.array([r["p"] for r in rows]), np.array([r["win"] for r in rows], float)
        out |= {"overall": _sum(rows), "by_market": sorted(({"league": k[0], "market": k[1], "label": label(*k), **_sum(v)} for k, v in by.items()), key=lambda x: -x["n"]),
                "calibration": _bins(p, h, np.linspace(0, 1, 11))}
    return out


def pack(r: PropRecord, o: PropResult | None) -> dict:
    d = {c.name: getattr(r, c.name) for c in r.__table__.columns if c.name != "evidence"}
    if o:
        d |= {c.name: clean(getattr(o, c.name)) if c.name in ("clv", "close_prob") else getattr(o, c.name) for c in o.__table__.columns if c.name != "record_id"}
    else:
        d["result"] = "pending" if r.game_start > utcnow() else "awaiting"
    d["market_label"], d["provider_name"] = label(r.league_id, r.market), PROVIDERS[r.provider].name if r.provider in PROVIDERS else r.provider
    return {k: v.isoformat() + "Z" if hasattr(v, "isoformat") else v for k, v in d.items()}
