"""Live accuracy. Reads only frozen predictions and their graded outcomes; back-tests are reported separately."""
from collections import defaultdict

import numpy as np
from sqlalchemy import select

from ..db import session
from ..models import Outcome, Prediction, PredictionEvent
from . import registry
from .modeling import _bins


def _score(rows):
    p = np.array([r["p"] for r in rows])
    h = np.array([r["hit"] for r in rows], float)
    out = {"n": len(rows), "hits": int(h.sum()), "hit_rate": float(h.mean()), "expected": float(p.mean()),
           "brier": float(np.mean((p - h) ** 2)), "mae": float(np.mean([r["err"] for r in rows]))}
    base = [r["base_err"] for r in rows if r["base_err"] is not None]
    # Mean error across categories with different units is only meaningful as a ratio to the simple baseline.
    out["mae_season_avg"] = float(np.mean(base)) if base else None
    return out


def summary(league: str | None = None) -> dict:
    with session() as s:
        q = select(Prediction, Outcome).join(Outcome, Outcome.prediction_id == Prediction.id)
        total = select(Prediction.id, Prediction.league_id)
        if league:
            q, total = q.where(Prediction.league_id == league), total.where(Prediction.league_id == league)
        data = s.execute(q).all()
        made = s.execute(total).all()
        ev = dict(s.execute(select(PredictionEvent.prediction_id, PredictionEvent.event)).all())
    ids = {i for i, _ in made}
    counts = {"made": len(made), "superseded": sum(1 for i, e in ev.items() if i in ids and e == "superseded"),
              "withdrawn": sum(1 for i, e in ev.items() if i in ids and e == "withdrawn"),
              "void": sum(1 for _, o in data if o.result == "void")}
    rows = [dict(p=x.probability, hit=o.result == "hit", err=abs(o.actual - x.projection), league=x.league_id, market=x.market, kind=x.kind,
                 date=o.settled_at.date().isoformat(), conf=x.confidence,
                 base_err=None if x.evidence["averages"]["season"] is None else abs(o.actual - x.evidence["averages"]["season"]))
            for x, o in data if o.result != "void"]
    counts["settled"] = len(rows)
    counts["pending"] = counts["made"] - counts["superseded"] - counts["withdrawn"] - counts["settled"] - counts["void"]
    out = {"counts": counts, "overall": None, "by_league": [], "by_market": [], "by_kind": [], "by_confidence": [], "calibration": [], "daily": []}
    if not rows:
        return out

    def group(key):
        g = defaultdict(list)
        for r in rows:
            g[key(r)].append(r)
        return g

    def label(lid, mk):
        mod = registry.get(lid)
        m = mod.spec.market(mk) if mod else None
        return m.label if m else mk

    out["overall"] = _score(rows)
    out["by_league"] = [{"league": k, **_score(v)} for k, v in group(lambda r: r["league"]).items()]
    out["by_market"] = sorted(({"league": k[0], "market": k[1], "label": label(*k), **_score(v)} for k, v in group(lambda r: (r["league"], r["market"])).items()), key=lambda x: -x["n"])
    out["by_kind"] = [{"kind": k, **_score(v)} for k, v in group(lambda r: r["kind"]).items()]
    out["by_confidence"] = [{"tier": k, **_score(v)} for k, v in sorted(group(lambda r: "High" if r["conf"] >= 75 else "Medium" if r["conf"] >= 55 else "Low").items())]
    p, h = np.array([r["p"] for r in rows]), np.array([r["hit"] for r in rows], float)
    out["calibration"] = _bins(p, h, np.array([0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 1.0]))
    out["daily"] = [{"date": k, **_score(v)} for k, v in sorted(group(lambda r: r["date"]).items())]
    return out
