"""What a player has actually done against the line on offer now, and how that line has moved. Counts of stored games and
stored quotes only: nothing here is an estimate."""
import threading
from collections import defaultdict
from statistics import median

from sqlalchemy import func, select

from ..core.module import clean, mean_or_none
from ..db import session
from ..models import OddsLadder, OddsQuote, PlayerGame, Projection, Team
from . import value
from .maths import fair

WINDOWS = (5, 10, 20)
_lock, _mem = threading.Lock(), {}


class Games:
    def __init__(self, rows):
        self.rows = rows

    def pick(self, pid, market) -> list[dict]:
        return [{"date": d, "season": y, "opp_id": o, "home": h, "game_id": g, "value": clean(st[market])} for d, y, o, h, g, st in self.rows.get(pid, ()) if st.get(market) is not None]


def _state():
    with session() as s:
        return s.scalar(select(func.count()).select_from(PlayerGame)), s.scalar(select(func.max(Projection.created_at)))


def games_of(pids) -> Games:
    """Played games of these players, oldest first. Kept in memory until new box scores arrive."""
    pids, state = {p for p in pids if p}, _state()
    with _lock:
        if _mem.get("state") != state:
            _mem.clear()
            _mem.update(state=state, rows={})
        have = _mem["rows"]
        need = sorted(pids - have.keys())
        for i in range(0, len(need), 300):
            part, got = need[i:i + 300], defaultdict(list)
            with session() as s:
                for r in s.execute(select(PlayerGame.player_id, PlayerGame.game_date, PlayerGame.season, PlayerGame.opp_id, PlayerGame.is_home, PlayerGame.game_id, PlayerGame.stats).where(
                        PlayerGame.player_id.in_(part), PlayerGame.played).order_by(PlayerGame.game_date)):
                    got[r[0]].append(tuple(r[1:]))
            have.update({p: got.get(p, []) for p in part})
        return Games(have)


def tally(vals, line) -> dict | None:
    if not vals:
        return None
    return {"n": len(vals), "avg": mean_or_none(vals), "over": sum(v > line for v in vals), "under": sum(v < line for v in vals), "push": sum(v == line for v in vals)}


def line_of(x) -> float:
    """The line everything is counted against: the most common confirmed one, otherwise the last one seen."""
    return x["compare"]["common"] if x["compare"]["common"] is not None else x["quotes"][0]["line"]


def against(x, hist, line) -> dict:
    """Averages and hit rates at one line. A window appears only when the player has that many games."""
    v = [g["value"] for g in hist]
    cur = [g for g in hist if hist and g["season"] == hist[-1]["season"]]
    opp = (x["opponent"] or {}).get("id")
    streak = 0
    for z in reversed(v):  # games in a row on the same side
        side = 1 if z > line else -1 if z < line else 0
        if not side or (streak and (streak > 0) != (side > 0)):
            break
        streak += side
    return {"line": line, "season": tally([g["value"] for g in cur], line), **{f"l{n}": tally(v[-n:], line) if len(v) >= n else None for n in WINDOWS},
            "home": tally([g["value"] for g in cur if g["home"]], line), "away": tally([g["value"] for g in cur if not g["home"]], line),
            "opponent": tally([g["value"] for g in hist if opp and g["opp_id"] == opp], line), "streak": streak}


def movement(rows) -> dict[str, list]:
    """For each prop, the middle line and the middle margin-free chance of the over each time a sportsbook changed."""
    keys = {q["key"]: (x["id"], q["kind"]) for x in rows for q in x["quotes"]}
    only = {x["id"]: ("sportsbook",) if any(q["kind"] == "sportsbook" for q in x["quotes"]) else ("exchange", "pickem") for x in rows}
    logs = defaultdict(list)
    for part in _parts([k for k, (pid, kind) in keys.items() if kind in only[pid]]):
        with session() as s:
            for r in s.execute(select(OddsQuote.key, OddsQuote.recorded_at, OddsQuote.line, OddsQuote.over, OddsQuote.under, OddsQuote.available).where(OddsQuote.key.in_(part)).order_by(OddsQuote.id)):
                logs[keys[r[0]][0]].append(r)
    out = {}
    for pid, rs in logs.items():
        steps, rs = [], sorted(rs, key=lambda r: r[1])
        # A sportsbook counts from the start at its first line, and at its last one after it is taken down. Otherwise the
        # middle would jump each time one joins or leaves, and that is not movement.
        now = {}
        for k, _, line, o, u, _ in rs:
            now.setdefault(k, (line, fair(o, u)))
        for i, (k, at, line, o, u, ok) in enumerate(rs):
            if ok:
                now[k] = (line, fair(o, u))
            if i + 1 < len(rs) and rs[i + 1][1] == at:
                continue  # the rest of the same refresh
            on = list(now.values())
            if on:
                mid = median(z[0] for z in on)
                f = [z[1][0] for z in on if z[1] and z[0] == mid]
                step = {"at": value.iso(at), "line": mid, "fair_over": clean(median(f)) if f else None, "books": len(on)}
                if steps and steps[-1]["line"] == mid and (step["fair_over"] is None or steps[-1]["fair_over"] is not None and abs(steps[-1]["fair_over"] - step["fair_over"]) < 0.005):
                    continue  # one sportsbook moved, the middle did not
                steps.append(step)
        out[pid] = steps
    return out


def ladders(keys) -> dict[str, list]:
    out = {}
    for part in _parts(list(keys)):
        with session() as s:
            out |= {r.key: {"lines": r.lines, "seen_at": value.iso(r.seen_at)} for r in s.scalars(select(OddsLadder).where(OddsLadder.key.in_(part)))}
    return out


def _parts(x, n=500):
    return [x[i:i + n] for i in range(0, len(x), n)]


def attach(rows) -> list[dict]:
    """Adds `analysis` to each prop."""
    g = games_of(x["player"]["id"] for x in rows)
    return [{**x, "analysis": against(x, g.pick(x["player"]["id"], x["market"]), line_of(x)) if x["player"]["id"] else None} for x in rows]


def abbreviations(lid) -> dict:
    with session() as s:
        return dict(s.execute(select(Team.id, Team.abbr).where(Team.league_id == lid)).all())
