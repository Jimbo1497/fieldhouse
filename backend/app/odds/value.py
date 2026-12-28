"""Puts each sportsbook line next to our estimate and decides, by fixed rules, what counts as an opportunity.

Words used here:
  implied   chance at which a price breaks even, margin included
  fair      the same chance with the bookmaker's margin taken out; needs a price on both sides
  market    the middle fair chance among sportsbooks showing the same line
  model     our calibrated chance from the projection at that exact line
  cautious  between model and market, after the model's lean across the category is taken out. The market gets half the say with one or
            two sportsbooks at the line and up to 80% with five or more, because many books that agree are hard to beat.
"""
import logging
import re
import threading
from collections import defaultdict
from datetime import timedelta
from statistics import median

import numpy as np
from sqlalchemy import func, select

from ..config import settings
from ..core import engine as eng
from ..core import registry
from ..core.modeling import paused
from ..core.module import clean, local_date
from ..db import session, utcnow
from ..models import Game, Injury, OddsCurrent, OddsEvent, Player, Projection, ProjectionLog, PropRecord, Sportsbook, Team
from . import track
from .books import BOOKS
from .markets import LEAGUES
from .maths import decimal, ev, fair, implied
from .providers import PROVIDERS

log = logging.getLogger("fieldhouse.odds")
MIN_EV, MIN_CAUTIOUS, MIN_GAP, MAX_GAP = 0.03, 0.02, 0.04, 0.18
MAX_SPREAD = 0.12  # an exchange price with a wider gap between buyers and sellers says little about the true chance
MIN_PEERS = 10  # this many props in a category are needed to measure whether the model leans one way across all of them
MIN_TESTS, MAX_CAL_ERROR, MIN_CALLS = 400, 0.035, 100


def probabilities(fit, mu, line):
    """(over, under, push) at any line. Near a coin flip the calibrator fitted on coin-flip lines applies; far from it, the
    one fitted on milestones. Between them the two are blended so the result has no jump."""
    def cal(raw):
        w = np.clip((0.30 - np.abs(raw - 0.5)) / 0.15, 0, 1)
        return w * fit.cal_edge(raw) + (1 - w) * fit.cal(raw)
    mu, line = np.asarray(mu, float), np.asarray(line, float)
    whole = line == np.floor(line)
    over = cal(fit.dist.over(mu, line))
    under = 1 - np.where(whole, cal(fit.dist.over(mu, np.maximum(line - 1, -1))), over)
    under = np.where(whole & (line <= 0), 0.0, under)
    return over, under, np.maximum(0, 1 - over - under)


def validation(lid: str, market: str, art=None, live=None) -> dict:
    """Has this category earned the right to an expected value? Every reason is shown to the user."""
    art = art or eng.artifact(lid)
    f = art["models"].get(market) if art else None
    if not f:
        return {"ok": False, "why": "There is no trained model for this category."}
    m, e = f.metrics, f.metrics["edge"]
    out = {"ok": True, "why": None, "tests": m["test_rows"], "calibration_error": clean(m["calibration_error"]), "skill": clean(m["skill_mae"]), "calls": e["n"],
           "hit_rate": clean(e["hit_rate"]), "expected": clean(e["expected"]), "test_from": m["test_from"], "test_to": m["test_to"], "mae": clean(m["mae"]), "live": live}
    pc = lambda v: f"{v * 100:.1f}"  # noqa: E731
    if m["test_rows"] < MIN_TESTS:
        out["why"] = f"The back-test covers only {m['test_rows']} games; {MIN_TESTS} are required."
    elif m["skill_mae"] <= 0:
        out["why"] = "In the back-test the model did not beat a plain season average here."
    elif m["calibration_error"] > MAX_CAL_ERROR:
        out["why"] = f"In the back-test its percentages were off by {pc(m['calibration_error'])} points on average; the limit is {pc(MAX_CAL_ERROR)}."
    elif paused(e):
        out["why"] = f"Back-tested calls here came in {pc(e['hit_rate'])}% of the time against {pc(e['expected'])}% claimed."
    elif e["n"] < MIN_CALLS:
        out["why"] = f"Only {e['n']} back-tested calls exist here; {MIN_CALLS} are required."
    elif live and live["n"] >= 50 and paused(live):
        out["why"] = f"Against real sportsbook lines it has won {pc(live['hit_rate'])}% where it claimed {pc(live['expected'])}%, so it is paused."
    out["ok"] = out["why"] is None
    return out


# ---------------------------------------------------------------- the board

_cache, _lock = {}, threading.Lock()


def _version():
    with session() as s:
        return (s.execute(select(func.max(OddsCurrent.seen_at), func.max(OddsCurrent.changed_at), func.count())).one()[:], s.scalar(select(func.max(Projection.created_at))),
                tuple(s.scalars(select(Sportsbook.id).where(Sportsbook.enabled).order_by(Sportsbook.id))), utcnow().replace(second=0))


def board() -> list[dict]:
    """Every upcoming prop with its quotes and our estimate. Rebuilt when lines or projections change, and each minute so ages stay right."""
    v = _version()
    with _lock:
        if _cache.get("v") != v:
            _cache["v"], _cache["rows"] = v, _build()
        return _cache["rows"]


def _by_id(s, model, ids):
    ids, out = list({i for i in ids if i}), {}
    for i in range(0, len(ids), 500):
        out |= {x.id: x for x in s.scalars(select(model).where(model.id.in_(ids[i:i + 500])))}
    return out


def iso(t):
    return t.isoformat() + "Z" if t else None


def _build() -> list[dict]:
    now = utcnow()
    limit = now - timedelta(minutes=settings().odds_max_age_minutes)
    with session() as s:
        books = {b.id: b.name for b in s.scalars(select(Sportsbook).where(Sportsbook.enabled))}
        cur = [r for r in s.scalars(select(OddsCurrent).where(OddsCurrent.start_time > now)) if r.book in books]
        if not cur:
            return []
        evs = {(e.provider, e.event_id): e for e in s.scalars(select(OddsEvent).where(OddsEvent.start_time > now))}
        games = _by_id(s, Game, [r.game_id for r in cur])
        players = _by_id(s, Player, [r.player_id for r in cur])
        teams = _by_id(s, Team, [t for g in games.values() for t in (g.home_id, g.away_id)])
        lids = {r.league_id for r in cur}
        proj = {(x.game_id, x.player_id, x.market): x for x in s.scalars(select(Projection).where(Projection.league_id.in_(lids)))}
        inj = {i.player_id: i for i in s.scalars(select(Injury).where(Injury.league_id.in_(lids)))}
    groups: dict[str, dict] = defaultdict(dict)
    for r in cur:  # the same sportsbook through two feeds: keep the line confirmed last
        old = groups[r.prop_id].get(r.book)
        if not old or (r.seen_at, r.available) > (old.seen_at, old.available):
            groups[r.prop_id][r.book] = r
    arts, live = {lid: eng.artifact(lid) for lid in lids}, track.live_record()
    checks: dict = {}
    team = lambda i: {"id": i, "abbr": teams[i].abbr, "name": teams[i].name, "color": teams[i].color, "logo": teams[i].logo} if i in teams else None  # noqa: E731
    rows, todo = [], defaultdict(list)
    for prop_id, by in groups.items():
        r = next(iter(by.values()))
        g, p, lg = games.get(r.game_id), players.get(r.player_id), LEAGUES[r.league_id]
        m, e = lg.market(r.market), evs.get((r.provider, r.event_id))
        if not m or (g and (g.status in ("live", "final", "postponed"))):
            continue
        pj = proj.get((r.game_id, r.player_id, r.market))
        i = inj.get(r.player_id)
        own = p.team_id if p else None
        start = (g.start_time if g else None) or r.start_time
        row = {"id": prop_id, "league": r.league_id, "league_name": lg.name, "sport": lg.sport, "market": m.key, "market_label": m.label, "unit": m.unit, "market_note": m.note,
               "start": iso(start), "date": local_date(start), "game_id": r.game_id, "linked": bool(p),
               "player": {"id": p.id if p else None, "name": r.player_name if p is None or (re.match(r"\w\. ", p.name) and not re.match(r"\w\.? ", r.player_name)) else p.name, "position": p.position if p else None, "headshot": p.headshot if p else None, "team_id": own},
               "team": team(own), "opponent": team(g.away_id if own == g.home_id else g.home_id) if g and own else None, "is_home": bool(g and own == g.home_id),
               "home": teams[g.home_id].name if g and g.home_id in teams else e.home if e else "?", "away": teams[g.away_id].name if g and g.away_id in teams else e.away if e else "?",
               "matchup": f"{teams[g.away_id].abbr} at {teams[g.home_id].abbr}" if g and g.home_id in teams and g.away_id in teams else f"{e.away} at {e.home}" if e else "?",
               "injury": {"status": i.status, "availability": i.availability, "injury": i.injury, "as_of": i.as_of} if i else None, "quotes": [], "estimate": None, "no_estimate": None, "_payload": None}
        for b, q in by.items():
            fresh = q.seen_at >= limit
            f = fair(q.over, q.under)
            row["quotes"].append({
                "key": q.key, "book": b, "book_name": books[b], "kind": BOOKS[b].kind if b in BOOKS else "sportsbook", "mark": BOOKS[b].mark if b in BOOKS else b[:3].upper(), "offshore": b in BOOKS and BOOKS[b].offshore, "provider": q.provider, "provider_name": PROVIDERS[q.provider].name if q.provider in PROVIDERS else q.provider,
                "line": q.line, "over": q.over, "under": q.under,
                "over_dec": round(decimal(q.over), 3) if q.over else None, "under_dec": round(decimal(q.under), 3) if q.under else None,
                "over_implied": clean(implied(q.over)) if q.over else None, "under_implied": clean(implied(q.under)) if q.under else None,
                "fair_over": clean(f[0]) if f else None, "margin": clean(f[1]) if f else None, "state": "off" if not q.available else "live" if fresh else "stale",
                "seen_at": iso(q.seen_at), "book_updated_at": iso(q.book_updated_at), "changed_at": iso(q.changed_at),
                "open": {"line": q.open_line, "over": q.open_over, "under": q.open_under, "at": iso(q.open_at), "source": q.open_source}, "line_moves": q.line_moves, "price_moves": q.price_moves})
        row["quotes"].sort(key=lambda q: ({"live": 0, "stale": 1, "off": 2}[q["state"]], BOOKS[q["book"]].rank if q["book"] in BOOKS else 99, q["book_name"]))
        art = arts.get(r.league_id)
        if (r.league_id, r.market) not in checks:
            checks[r.league_id, r.market] = validation(r.league_id, r.market, art, live.get((r.league_id, r.market)))
        if pj and art and r.market in art["models"] and pj.payload.get("version") in (None, art["version"]):
            pay = pj.payload
            row["_payload"] = pay
            row["estimate"] = {"projection": clean(pj.mean), "made_at": iso(pj.created_at), "model_version": art["version"], "averages": pay["averages"], "range": pay["range"],
                               "exposure": pay["exposure"], "opponent": pay["opponent"], "certainty": pay.get("certainty", 1.0), "cv": pay.get("cv", 0.5), "validation": checks[r.league_id, r.market]}
            todo[r.league_id, r.market].append(row)
        else:
            row["no_estimate"] = _why_none(r, p, g, art, i)
        rows.append(row)
    for (lid, mk), rs in todo.items():  # one vector per category: far faster than one player at a time
        flat = [(x, q) for x in rs for q in x["quotes"]]
        o, u, ps = probabilities(arts[lid]["models"][mk], [x["_payload"]["mu"] for x, _ in flat], [q["line"] for _, q in flat])
        for (_, q), a, b, c in zip(flat, o, u, ps):
            q["p_over"], q["p_under"], q["p_push"] = clean(a), clean(b), clean(c)
    for x in rows:
        _compare(x)
    lean = _lean(rows)
    for x in rows:
        x["_lean"] = lean.get((x["league"], x["market"]), 0.0)
        x["value"] = _judge(x)
    rows.sort(key=lambda x: (x["start"], x["matchup"], x["player"]["name"], x["market"]))
    return rows


def _why_none(r, p, g, art, i) -> str:
    if not g:
        return "This game could not be matched to our schedule, so only the sportsbooks are compared."
    if not p:
        return "This player could not be matched to one player on either roster, so only the sportsbooks are compared."
    if i and i.availability in ("out", "doubtful"):
        return f"No projection: listed {i.status} on the injury report."
    if not art or r.market not in art["models"]:
        return "There is no model for this category."
    return "No projection: too few games, too small a role, or outside the expected line-up."


def _compare(x):
    """Differences between sportsbooks. Only confirmed lines take part."""
    live = [q for q in x["quotes"] if q["state"] == "live"]
    c = {"books": len(live), "low": None, "high": None, "common": None, "line_gap": 0, "price_gap": None, "meaningful": False, "best_over": None, "best_under": None, "line_over": None, "line_under": None}
    if live:
        # Sportsbooks set the reference line. A pick'em app or an exchange does so only when nothing else is there, because
        # an exchange sits at round thresholds and would look like a disagreement.
        kinds = lambda *k: [q for q in live if q["kind"] in k]  # noqa: E731
        core = kinds("sportsbook") or kinds("pickem") or live
        lines = [q["line"] for q in core]
        n = {v: lines.count(v) for v in set(lines)}
        mid = median(lines)
        c["common"] = max(n, key=lambda v: (n[v], -abs(v - mid), -v))
        lines = [q["line"] for q in kinds("sportsbook", "pickem") or live]
        c["low"], c["high"] = min(lines), max(lines)
        c["line_gap"] = round(c["high"] - c["low"], 2)
        same = [q for q in live if q["line"] == c["common"] and q["kind"] != "pickem"]
        gaps = [max(v) - min(v) for v in ([q[s] for q in same if q[s]] for s in ("over_implied", "under_implied")) if len(v) > 1]
        c["price_gap"] = clean(max(gaps)) if gaps else None
        c["meaningful"] = (c["line_gap"] >= max(0.5, 0.03 * c["common"]) and len(live) > 1) or (c["price_gap"] or 0) >= 0.03
        for q in live:
            peers = [z["fair_over"] for z in live if z["line"] == q["line"] and z["fair_over"] is not None and z["kind"] != "pickem" and (z["kind"] != "exchange" or z["margin"] <= MAX_SPREAD)]
            q["market_over"], q["market_books"] = (clean(median(peers)), len(peers)) if peers else (None, 0)
        for side in ("over", "under"):
            # The easiest number to beat, whatever it pays: the lowest for an over, the highest for an under.
            if len(live) > 1 and c["line_gap"]:
                at = (min if side == "over" else max)(lines)
                who = [q for q in live if q["line"] == at and q["kind"] != "exchange"]
                c["line_" + side] = {"line": at, "books": [{"book": q["book"], "book_name": q["book_name"], "price": q[side]} for q in who]}
            have = [q for q in live if q[side] and q["kind"] != "pickem"]  # a pick'em app pays by entry, so its price is never a best price
            if len(have) < 2:
                continue  # one verified price is not a comparison
            est = [q for q in have if q.get("p_over") is not None]
            if est:  # different lines and prices together: the best return under our estimate
                b, basis = max(est, key=lambda q: ev(q["p_" + side], q["p_push"], q[side])), "estimate"
            else:  # without an estimate only identical lines can be ranked
                at = [q for q in have if q["line"] == c["common"]]
                if len(at) < 2:
                    continue
                b, basis = max(at, key=lambda q: q[side + "_dec"]), "price"
            c["best_" + side] = {"book": b["book"], "book_name": b["book_name"], "line": b["line"], "price": b[side], "basis": basis}
    x["compare"] = c


def _lean(rows) -> dict:
    """How far the model's chance of the over sits from the market's across a whole category, in the middle. When it is well
    below the market for nearly everyone, a gap on one player is mostly that lean and says little about the player."""
    by = defaultdict(list)
    for x in rows:
        z = [q["p_over"] / max(1e-9, 1 - q["p_push"]) - q["market_over"] for q in x["quotes"] if q["state"] == "live" and q.get("p_over") is not None and q.get("market_over") is not None]
        if z:
            by[x["league"], x["market"]].append(median(z))
    return {k: median(v) for k, v in by.items() if len(v) >= MIN_PEERS}


def hold(x, b) -> str | None:
    """What stops this side from being listed as an opportunity, most basic reason first."""
    i = x["injury"]
    if b["_ev"] < MIN_EV or b["gap"] < MIN_GAP or b.get("_evl", b["_evc"]) < MIN_CAUTIOUS:
        return "no_gap"
    if not x["estimate"]["validation"]["ok"]:
        return "not_validated"
    if i and i["availability"] in ("out", "doubtful"):
        return "unavailable"
    if b["gap"] > MAX_GAP:
        return "too_large"
    if not any(q["kind"] == "sportsbook" and q["state"] == "live" and q.get("line") == b.get("line") for q in x["quotes"]):
        return "exchange_only"
    if b["gap"] - (1 if b["side"] == "over" else -1) * x.get("_lean", 0.0) < MIN_GAP or b["_evc"] < MIN_CAUTIOUS:
        return "leaning"
    return None


def _side(x, q, side) -> dict:
    p, push, price = q["p_" + side], q["p_push"], q[side]
    cond = p / max(1e-9, 1 - push)
    mk = q.get("market_over")
    market = None if mk is None else mk if side == "over" else 1 - mk
    ref = market if market is not None else implied(price)  # one-sided: the margin stays in, which makes the test harder
    say = max(0.2, 1 / max(2, q.get("market_books") or 0))  # the model's share
    lean = (1 if side == "over" else -1) * x.get("_lean", 0.0)
    cautious = min(1.0, max(0.0, say * (cond - lean) + (1 - say) * ref))
    plain = say * cond + (1 - say) * ref
    ok = x["estimate"]["validation"]["ok"]
    return {"book": q["book"], "book_name": q["book_name"], "key": q["key"], "provider": q["provider"], "side": side, "line": q["line"], "price": price, "decimal": round(decimal(price), 3), "seen_at": q["seen_at"],
            "p_model": clean(p), "p_push": clean(push), "p_model_no_push": clean(cond), "p_implied": clean(implied(price)), "p_market": clean(market), "one_sided": market is None, "market_books": q.get("market_books", 0),
            "gap": clean(cond - ref), "cautious": clean(cautious), "say": round(say, 2), "ev": clean(ev(p, push, price)) if ok else None, "ev_cautious": clean(cautious * decimal(price) - 1) if ok else None,
            "_ev": ev(p, push, price), "_evc": cautious * decimal(price) - 1, "_evl": plain * decimal(price) - 1}


def _judge(x) -> dict | None:
    """The best side at the best sportsbook, and whether it qualifies. `held` says what stopped it."""
    est = x["estimate"]
    if not est:
        return None
    opts = [_side(x, q, s) for q in x["quotes"] if q["state"] == "live" and q["kind"] != "pickem" for s in ("over", "under") if q[s]]
    if not opts:
        return None
    b = max(opts, key=lambda o: o["_evc"])
    held = hold(x, b)
    b["held"], b["qualifies"] = held, held is None
    b["score"], b["parts"], b["confidence"], b["confidence_parts"] = _score(x, b)
    b["risks"] = risks(x, b)
    for k in ("_ev", "_evc", "_evl"):
        b.pop(k)
    return b


HELD = {"no_gap": "Our estimate and the price are too close to call it value", "not_validated": "The model has not proved itself in the category",
        "unavailable": "The player is listed out or doubtful", "too_large": "The gap is so large that the sportsbooks probably know something the data does not",
        "exchange_only": "Only an exchange prices this line, and no sportsbook confirms the number", "leaning": "The model leans the same way on nearly every player in the category, so the gap is not about this one"}


def _score(x, b):
    est, pay, sg = x["estimate"], x["_payload"], 1 if b["side"] == "over" else -1
    v, u = est["validation"], lambda z: float(np.clip(z, 0, 1))
    sd = max(0.5, (est["range"]["p75"] - est["range"]["p25"]) / 1.35)
    match = 0.5 + sg * ((est["opponent"].get("factor") or 1) - 1) / 0.2
    record = 1 - (v.get("calibration_error") or 0.05) / 0.05 if v["ok"] else 0
    reliable = 0.6 * u(b["market_books"] / 4) + 0.4 * (0 if (pay.get("freshness") or {}).get("unreported_games") else 1)
    parts = [("Price against a cautious estimate", 25, b["_evc"] / 0.06), ("Probability above the market's", 15, (b["gap"] - 0.02) / 0.10), ("Projection against the line", 10, sg * (est["projection"] - b["line"]) / sd / 0.5),
             ("Model's back-tested accuracy", 15, record), ("Matchup", 10, match), ("Injuries and line-up certainty", 10, est["certainty"]), ("Steady playing time", 5, 1 - est["cv"] / 0.6), ("Data reliability", 10, reliable)]
    rows = [{"label": a, "max": m, "score": round(m * u(z), 1)} for a, m, z in parts]
    conf = [("Back-tested accuracy", 40, record), ("Injuries and line-up certainty", 25, est["certainty"]), ("Steady playing time", 15, 1 - est["cv"] / 0.6), ("Data reliability", 20, reliable)]
    crow = [{"label": a, "max": m, "score": round(m * u(z), 1)} for a, m, z in conf]
    return round(sum(r["score"] for r in rows)), rows, round(sum(r["score"] for r in crow)), crow


def risks(x, b) -> list[str]:
    """What argues against this side, from stored numbers only. Most important first."""
    est, pay, over, out = x["estimate"], x["_payload"], b["side"] == "over", []
    sg, i, a, ex = 1 if over else -1, x["injury"], est["averages"], est["exposure"]
    if i and i["availability"] in ("out", "doubtful", "questionable"):
        out.append(f"{x['player']['name']} is listed {i['status']}" + (f" ({i['injury']})" if i["injury"] else "") + ".")
    if sg * (est["projection"] - b["line"]) < 0:
        out.append(f"The average projection of {est['projection']:.1f} is on the other side of the line of {b['line']:g}. The case rests on the price, not on the average.")
    s = a.get("season")
    if s is not None and sg * (s - b["line"]) < 0:
        out.append(f"The season average of {s:.1f} is {'below' if over else 'above'} the line.")
    w = next((k for k in ("l5", "l10") if a.get(k) is not None), None)
    if w and sg * (a[w] - b["line"]) < 0:
        out.append(f"The last {w[1:]} games average {a[w]:.1f}, also {'below' if over else 'above'} the line." if s is not None and sg * (s - b["line"]) < 0 else f"The last {w[1:]} games average {a[w]:.1f}, {'below' if over else 'above'} the line.")
    f = est["opponent"].get("factor") or 1
    if sg * (f - 1) < -0.02:
        out.append(f"The opponent allows {abs(f - 1) * 100:.0f}% {'less' if f < 1 else 'more'} than expected in this category.")
    if pay.get("questionable"):
        q = pay["questionable"][:3]
        out.append(f"{', '.join(q)} {'is' if len(q) == 1 else 'are'} questionable on the same team, so roles may change.")
    if est["cv"] >= 0.35:
        out.append(f"{ex['label']} varies by about {est['cv'] * 100:.0f}% from game to game.")
    team_d = next((z["delta"] for z in pay["drivers"]["steps"] if z["key"] == "team"), 0) or 0
    if sg * team_d > 0.12 * abs(est["projection"]):
        out.append("Much of the projection depends on which team-mates play.")
    if b["market_books"] < 2:
        out.append("Only one sportsbook prices this exact line on both sides, so there is no second opinion on the odds." if b["market_books"] else "Only one side is priced, so the bookmaker's margin cannot be measured.")
    if pay.get("freshness") and not pay["freshness"].get("injuries_known"):
        out.append("No injury feed is connected for this league.")
    if x["market_note"]:
        out.append(x["market_note"])
    out.append(f"Even if the estimate is exactly right, this loses {(1 - b['p_model_no_push']) * 100:.0f}% of the time.")
    if (pay.get("freshness") or {}).get("unreported_games"):
        out.append("Some recent games are not in the statistics yet.")
    return out


# ---------------------------------------------------------------- freezing what we said

_rec = threading.Lock()


def record() -> dict:
    """Write down each comparable prop once, each opportunity once, and every later move of our own projection."""
    done = {"tracked": 0, "pick": 0, "log": 0}
    with _rec:
        rows = [x for x in board() if x["estimate"] and x["game_id"] and x["player"]["id"] and x["compare"]["common"] is not None]
        if not rows:
            return done
        with session() as s:
            have, last = set(), {}
            ids = [x["id"] for x in rows]
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                have |= set(s.execute(select(PropRecord.stage, PropRecord.prop_id).where(PropRecord.prop_id.in_(part))).all())
                for z in s.scalars(select(ProjectionLog).where(ProjectionLog.prop_id.in_(part)).order_by(ProjectionLog.id)):
                    last[z.prop_id] = z
            for x in rows:
                line, est = x["compare"]["common"], x["estimate"]
                at = [q for q in x["quotes"] if q["state"] == "live" and q["line"] == line and q["kind"] != "pickem"]
                at = [q for q in at if q["over"] or q["under"]]
                if not at:
                    continue  # a line without a price cannot be graded as a bet
                mid = sorted(at, key=lambda q: (q["fair_over"] is None, q["fair_over"] or 0, q["book"]))
                two = [q for q in mid if q["fair_over"] is not None]
                q = two[len(two) // 2] if two else mid[0]
                o = last.get(x["id"])
                if not o or o.line != line or abs(o.projection - est["projection"]) > 0.02 * max(1, abs(o.projection)):
                    s.add(ProjectionLog(prop_id=x["id"], league_id=x["league"], projection=est["projection"], line=line, p_over=q["p_over"], fair_over=q.get("market_over"), model_version=est["model_version"]))
                    done["log"] += 1
                if ("tracked", x["id"]) not in have:
                    sides = [z for z in ("over", "under") if q[z]]
                    b = max((_side(x, q, z) for z in sides), key=lambda z: z["gap"])
                    s.add(_frozen("tracked", x, b))
                    done["tracked"] += 1
                if x["value"] and x["value"]["qualifies"] and ("pick", x["id"]) not in have:
                    s.add(_frozen("pick", x, x["value"]))
                    done["pick"] += 1
    return done


def _frozen(stage, x, b) -> PropRecord:
    from datetime import datetime
    est, pay = x["estimate"], x["_payload"]
    e = {"averages": est["averages"], "range": est["range"], "validation": est["validation"]}
    if stage == "pick":
        e |= {"parts": b["parts"], "confidence_parts": b["confidence_parts"], "risks": b["risks"], "exposure": est["exposure"], "opponent": est["opponent"], "drivers": pay["drivers"], "injury": x["injury"],
              "absences": pay.get("absences"), "quotes": [{k: q.get(k) for k in ("book_name", "provider", "line", "over", "under", "state", "seen_at")} for q in x["quotes"]]}
    return PropRecord(stage=stage, prop_id=x["id"], quote_key=b["key"], league_id=x["league"], game_id=x["game_id"], player_id=x["player"]["id"], market=x["market"], book=b["book"], provider=b["provider"],
                      side=b["side"], line=b["line"], price=b["price"], projection=est["projection"], p_model=b["p_model"], p_push=b["p_push"], p_fair=b["p_market"], p_implied=b["p_implied"], ev=b["ev"],
                      score=b.get("score"), confidence=b.get("confidence"), model_version=est["model_version"], evidence=e, game_start=datetime.fromisoformat(x["start"][:-1]))
