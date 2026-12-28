"""Routes for sportsbook lines. Provider keys go in through the admin routes and never come out."""
import threading
from collections import Counter
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..config import settings
from ..core.module import clean
from ..db import session, utcnow
from ..models import (OddsCurrent, OddsError, OddsProvider, OddsPull, OddsQuote, Player, ProjectionLog, PropRecord, PropResult, Sportsbook, Team)
from . import analysis, collect, track, value, vault, why
from .books import BOOKS
from .markets import LEAGUES
from .maths import decimal, fair
from .providers import NOT_CONNECTED, PROVIDERS
from .providers.base import ProviderError

router = APIRouter(prefix="/api/odds")
admin_router = APIRouter(prefix="/api/admin/odds")  # main.py adds the token check
iso = value.iso


def _traits(bid) -> dict:
    b = BOOKS.get(bid)
    return {"kind": b.kind, "offshore": b.offshore, "mark": b.mark, "rank": b.rank, "feeds": [PROVIDERS[i].name for i in PROVIDERS if i in b.ids]} if b else {"kind": "sportsbook", "offshore": False, "mark": bid[:3].upper(), "rank": 99, "feeds": []}


def public(x: dict) -> dict:
    return {k: v for k, v in x.items() if not k.startswith("_")}


# ---------------------------------------------------------------- state of the feeds

@router.get("/status")
def status():
    with session() as s:
        pr = {r.id: r for r in s.scalars(select(OddsProvider))}
        books = list(s.scalars(select(Sportsbook).order_by(Sportsbook.known.desc(), Sportsbook.name)))
        n = dict(s.execute(select(OddsCurrent.book, func.count(OddsCurrent.prop_id.distinct())).where(OddsCurrent.start_time > utcnow(), OddsCurrent.available).group_by(OddsCurrent.book)).all())
        total = s.scalar(select(func.count()).select_from(OddsQuote))
    on = [i for i, r in pr.items() if i in PROVIDERS and r.enabled and vault.source(i, r)]
    # `sportsbooks`: whether a feed that carries sportsbooks is on, as opposed to the open exchange data alone.
    return {"connected": bool(on), "sportsbooks": any(not PROVIDERS[i].keyless for i in on), "providers": [{"id": i, "name": p.name, "signup": p.signup, "docs": p.docs, "needs": p.needs, "limits": p.limits, "covers": p.covers, "keyless": p.keyless,
                                                  "plans": [{"name": a, "price": b, "gives": c} for a, b, c in p.plans], "plans_checked": p.checked, "env": p.env.upper(), "connected": i in on, "status": pr[i].status,
                                                  "last_success": iso(pr[i].last_success), "next_due": iso(pr[i].next_due) if i in on else None, "leagues": collect.config(pr[i])["leagues"]} for i, p in PROVIDERS.items()],
            "books": [{"id": b.id, "name": b.name, "enabled": b.enabled, "known": b.known, "lines": n.get(b.id, 0), "last_seen": iso(b.last_seen), "note": BOOKS[b.id].note if b.id in BOOKS else "", **_traits(b.id)} for b in books],
            "not_connected": [{"name": a, "why": b, "url": c} for a, b, c in NOT_CONNECTED],
            "leagues": [{"id": x.id, "name": x.name, "sport": x.sport, "markets": [{"key": m.key, "label": m.label} for m in x.markets], "providers": [i for i, p in PROVIDERS.items() if p.league(x.id)]} for x in LEAGUES.values()],
            "max_age_minutes": settings().odds_max_age_minutes, "scheduler": settings().enable_scheduler, "recorded_changes": total, "now": iso(utcnow()),
            "rules": {"min_ev": value.MIN_EV, "min_gap": value.MIN_GAP, "max_gap": value.MAX_GAP, "min_tests": value.MIN_TESTS, "max_calibration_error": value.MAX_CAL_ERROR}}


# ---------------------------------------------------------------- filters shared by every list

class F:
    def __init__(self, league: str = "", sport: str = "", books: str = "", player: str = Query("", max_length=80), player_id: str = "", team: str = Query("", max_length=80), game: str = "", market: str = "", date: str = "",
                 side: str = Query("", pattern="^(|over|under)$"), min_odds: int | None = Query(None, ge=-100000, le=100000), max_odds: int | None = Query(None, ge=-100000, le=100000)):
        self.league, self.sport, self.player, self.player_id, self.team, self.game, self.market, self.date, self.side = league, sport, player.lower().split(), player_id, team.lower(), game, market, date, side
        self.books = {b for b in books.split(",") if b}
        self.lo = decimal(min_odds) if min_odds and abs(min_odds) >= 100 else None
        self.hi = decimal(max_odds) if max_odds and abs(max_odds) >= 100 else None

    def scope(self, x):
        return (not self.league or x["league"] == self.league) and (not self.sport or x["sport"] == self.sport)

    def price(self, p):
        return p is not None and (self.lo is None or decimal(p) >= self.lo) and (self.hi is None or decimal(p) <= self.hi)

    def keep(self, x):
        names = " ".join([x["home"], x["away"], x["matchup"], (x["team"] or {}).get("abbr") or ""]).lower()
        if not (self.scope(x) and (not self.market or x["market"] == self.market) and (not self.game or x["matchup"] + x["date"] == self.game or x["game_id"] == self.game) and (not self.date or x["date"] == self.date)
                and (not self.player_id or x["player"]["id"] == self.player_id) and all(w in x["player"]["name"].lower() for w in self.player)):
            return False
        return not self.team or (self.team in ((x["team"]["name"] + " " + x["team"]["abbr"]).lower()) if x["team"] else self.team in names)

    def narrow(self, x):
        """The same prop seen through the sportsbooks the user picked. The market's fair chance still uses every confirmed one."""
        if not self.books:
            return x
        qs = [q for q in x["quotes"] if q["book"] in self.books]
        if not qs:
            return None
        y = {**x, "quotes": [dict(q) for q in qs]}
        keep = {q["key"]: (q.get("market_over"), q.get("market_books", 0)) for q in qs}
        value._compare(y)
        for q in y["quotes"]:
            q["market_over"], q["market_books"] = keep[q["key"]]
        y["value"] = value._judge(y)
        return y


def facets(rows, f: F):
    rows = [x for x in rows if f.scope(x)]
    games = {x["matchup"] + x["date"]: {"id": x["matchup"] + x["date"], "label": x["matchup"], "start": x["start"], "league": x["league"]} for x in rows}
    return {"leagues": sorted({(x["league"], x["league_name"]) for x in value.board()}), "sports": sorted({x["sport"] for x in value.board()}), "markets": sorted({(x["market"], x["market_label"]) for x in rows}, key=lambda z: z[1]),
            "games": sorted(games.values(), key=lambda g: g["start"]), "dates": sorted({x["date"] for x in rows}), "books": sorted({(q["book"], q["book_name"]) for x in rows for q in x["quotes"]}, key=lambda z: z[1])}


@router.get("/board")
def board(f: F = Depends(), sort: str = Query("start", pattern="^(start|gap|books|player)$"), only: str = Query("all", pattern="^(all|differences|live)$"), limit: int = Query(40, ge=1, le=200), offset: int = Query(0, ge=0)):
    base = value.board()
    rows = [y for x in base if f.keep(x) and (y := f.narrow(x))]
    if f.side or f.lo or f.hi:
        rows = [x for x in rows if any(f.price(q[s]) for q in x["quotes"] if q["state"] == "live" for s in ([f.side] if f.side else ["over", "under"]))]
    diff = sum(x["compare"]["meaningful"] for x in rows)
    n_live = sum(x["compare"]["books"] > 0 for x in rows)
    if only != "all":
        rows = [x for x in rows if (x["compare"]["meaningful"] if only == "differences" else x["compare"]["books"] > 0)]
    if sort == "gap":
        rows.sort(key=lambda x: -(x["compare"]["line_gap"] / max(1, x["compare"]["common"] or 1) + (x["compare"]["price_gap"] or 0)))
    elif sort == "books":
        rows.sort(key=lambda x: -x["compare"]["books"])
    elif sort == "player":
        rows.sort(key=lambda x: x["player"]["name"])
    # The sportsbook most often holding the better number, among props where two or more could be compared.
    wins = Counter(b["book_name"] for x in rows for b in (x["compare"]["best_over"], x["compare"]["best_under"]) if b)
    return {"total": len(rows), "differences": diff, "live": n_live, "leaders": wins.most_common(8), "rows": [public(x) for x in rows[offset:offset + limit]], "facets": facets(base, f)}


@router.get("/opportunities")
def opportunities(f: F = Depends(), min_score: int = Query(0, ge=0, le=100), sort: str = Query("score", pattern="^(score|ev|gap|probability|start)$"), limit: int = Query(40, ge=1, le=200), offset: int = Query(0, ge=0)):
    base = value.board()
    rows, held = [], Counter()
    for x in base:
        if not f.keep(x) or not (y := f.narrow(x)):
            continue
        v = y["value"]
        if not v:
            held["no_estimate" if y["compare"]["books"] else "stale"] += 1
        elif not v["qualifies"]:
            held[v["held"]] += 1
        elif (not f.side or v["side"] == f.side) and (not (f.lo or f.hi) or f.price(v["price"])) and v["score"] >= min_score:
            rows.append(y)
        else:
            held["filtered"] += 1
    rows.sort(key={"score": lambda x: -x["value"]["score"], "ev": lambda x: -x["value"]["ev"], "gap": lambda x: -x["value"]["gap"], "probability": lambda x: -x["value"]["p_model"], "start": lambda x: x["start"]}[sort])
    words = {**value.HELD, "no_estimate": "No projection exists for the player and category", "stale": "The line has not been confirmed recently", "filtered": "Hidden by your filters"}
    return {"total": len(rows), "examined": len(rows) + sum(held.values()), "held": [{"id": k, "why": words[k], "n": n} for k, n in held.most_common()], "rows": [public(x) for x in rows[offset:offset + limit]], "facets": facets(base, f)}


@router.get("/props/{pid}")
def prop(pid: str, book: str = "", side: str = Query("", pattern="^(|over|under)$")):
    x = next((z for z in value.board() if z["id"] == pid), None)
    if not x:
        raise HTTPException(404, "This prop is no longer upcoming or no longer listed")
    b = x["value"]
    if x["estimate"] and (book or side):
        q = next((q for q in x["quotes"] if q["state"] == "live" and q["kind"] != "pickem" and (not book or q["book"] == book) and q[side or "over"]), None)
        if q and (not b or (q["book"], side or "over") != (b["book"], b["side"])):
            b = value._side(x, q, side or "over")
            b["held"] = value.hold(x, b)
            b["qualifies"] = b["held"] is None
            b["score"], b["parts"], b["confidence"], b["confidence_parts"] = value._score(x, b)
            b["risks"] = value.risks(x, b)
            b.pop("_ev"), b.pop("_evc"), b.pop("_evl")
    hist = why.history(x)
    line = b["line"] if b else x["compare"]["common"] if x["compare"]["common"] is not None else x["quotes"][0]["line"]
    keys = {q["key"]: q["book_name"] for q in x["quotes"]}
    with session() as s:
        logs = [dict(book=keys[r.key], change=r.change, line=r.line, over=r.over, under=r.under, available=r.available, at=iso(r.recorded_at), book_updated_at=iso(r.book_updated_at)) for r in s.scalars(select(OddsQuote).where(OddsQuote.key.in_(list(keys))).order_by(OddsQuote.id))]
        proj = [dict(at=iso(r.recorded_at), projection=r.projection, line=r.line, p_over=r.p_over, fair_over=r.fair_over) for r in s.scalars(select(ProjectionLog).where(ProjectionLog.prop_id == pid).order_by(ProjectionLog.id))]
        abbr = dict(s.execute(select(Team.id, Team.abbr).where(Team.league_id == x["league"])).all())
        rec = [track.pack(r, None) for r in s.scalars(select(PropRecord).where(PropRecord.prop_id == pid))]
    return {**public(x), "chosen": b, "line": line, "history": [{**g, "opp": abbr.get(g["opp_id"], "?")} for g in hist[-20:]], "record": why.record(x, line, hist), "sections": why.explain(x, b, hist) if b else [],
            "changes": logs, "projections": proj, "records": rec, "drivers": (x["_payload"] or {}).get("drivers")}


# ---------------------------------------------------------------- prop tracking

def _rate(x, w, side):
    z = (x["analysis"] or {}).get(w)
    return z[side] / z["n"] if z else None


def _down(v):
    return (v is None, -(v or 0))


SORTS = {"start": lambda x, s: (x["start"], x["matchup"], x["player"]["name"]), "player": lambda x, s: (x["player"]["name"], x["market_label"]), "books": lambda x, s: -x["compare"]["books"],
         "updated": lambda x, s: _Rev(max(q["seen_at"] for q in x["quotes"])), "moved": lambda x, s: _Rev(max((q["changed_at"] for q in x["quotes"] if q["line_moves"] or q["price_moves"]), default="")),
         "line": lambda x, s: -analysis.line_of(x), "gap": lambda x, s: -(x["compare"]["line_gap"] / max(1, x["compare"]["common"] or 1) + (x["compare"]["price_gap"] or 0)),
         "edge": lambda x, s: _down(x["value"]["gap"] if x["value"] else None),
         **{w: (lambda w: lambda x, s: _down(_rate(x, w, s or "over") if s else max((r for r in (_rate(x, w, "over"), _rate(x, w, "under")) if r is not None), default=None)))(w) for w in ("l5", "l10", "l20", "season", "opponent")}}


class _Rev:
    """Newest first for text times."""
    def __init__(self, v):
        self.v = v

    def __lt__(self, o):
        return self.v > o.v


def _tracked(x, moved, ladder=None, games=None, abbr=None) -> dict:
    steps = moved.get(x["id"], [])
    out = {**public(x), "movement": {"steps": steps, "from": steps[0] if steps else None, "to": steps[-1] if steps else None},
           "updated_at": max(q["seen_at"] for q in x["quotes"])}
    if games is not None:
        out["history"] = [{**g, "opp": abbr.get(g["opp_id"], "?"), "over": g["value"] > x["analysis"]["line"] if x["analysis"] else None} for g in games[-60:]]
        # The same record at every line a sportsbook offers, so choosing one compares like with like.
        out["records"] = {f"{ln:g}": analysis.against(x, games, ln) for ln in sorted({q["line"] for q in x["quotes"]} | {ln[0] for q in x["quotes"] for ln in (ladder or {}).get(q["key"], {"lines": []})["lines"]})}
    if ladder is not None:
        out["ladders"] = [{"book": q["book"], "book_name": q["book_name"], **ladder[q["key"]]} for q in x["quotes"] if q["key"] in ladder and q["state"] == "live"]
    return out


@router.get("/tracking")
def tracking(f: F = Depends(), sort: str = Query("start", pattern="^(" + "|".join(SORTS) + ")$"), only: str = Query("all", pattern="^(all|live|differences|moved|compared)$"), min_rate: int = Query(0, ge=0, le=100),
             window: str = Query("l10", pattern="^(season|l5|l10|l20|opponent)$"), limit: int = Query(40, ge=1, le=200), offset: int = Query(0, ge=0)):
    """Every tracked prop: all sportsbooks side by side, the best number for each side, and the player's record at the line."""
    base = value.board()
    rows = [y for x in base if f.keep(x) and (y := f.narrow(x))]
    if f.lo or f.hi:
        rows = [x for x in rows if any(f.price(q[s]) for q in x["quotes"] if q["state"] == "live" for s in ([f.side] if f.side else ["over", "under"]))]
    rows = analysis.attach(rows)
    keep = {"all": lambda x: True, "live": lambda x: x["compare"]["books"] > 0, "differences": lambda x: x["compare"]["meaningful"], "compared": lambda x: x["compare"]["books"] > 1,
            "moved": lambda x: any(q["line_moves"] or q["price_moves"] for q in x["quotes"])}
    n = {k: sum(map(v, rows)) for k, v in keep.items()}
    rows = [x for x in rows if keep[only](x)]
    if min_rate:
        rows = [x for x in rows if max((r for s in ([f.side] if f.side else ["over", "under"]) if (r := _rate(x, window, s)) is not None), default=-1) * 100 >= min_rate]
    rows.sort(key=lambda x: SORTS[sort](x, f.side))
    page = rows[offset:offset + limit]
    moved = analysis.movement(page)
    return {"total": len(rows), "counts": n, "books": len({q["book"] for x in rows for q in x["quotes"] if q["state"] == "live"}), "players": len({x["player"]["id"] or x["player"]["name"] for x in rows}),
            "rows": [_tracked(x, moved) for x in page], "facets": facets(base, f), "now": iso(utcnow())}


@router.get("/players/{pid}")
def player_lines(pid: str):
    """Everything on offer for one player, each prop with the player's record at that line, every sportsbook and the line's movement."""
    with session() as s:
        if not s.get(Player, pid):
            raise HTTPException(404, "Player not found")
    rows = analysis.attach([x for x in value.board() if x["player"]["id"] == pid])
    order = {m.key: i for lg in LEAGUES.values() for i, m in enumerate(lg.markets)}
    rows.sort(key=lambda x: (x["start"], order.get(x["market"], 99)))
    moved, lad = analysis.movement(rows), analysis.ladders(q["key"] for x in rows for q in x["quotes"])
    g, abbr = analysis.games_of([pid]), analysis.abbreviations(rows[0]["league"]) if rows else {}
    return {"rows": [_tracked(x, moved, lad, g.pick(pid, x["market"]), abbr) for x in rows], "now": iso(utcnow()), "max_age_minutes": settings().odds_max_age_minutes}


# ---------------------------------------------------------------- line movement

@router.get("/moves")
def moves(f: F = Depends(), kind: str = Query("all", pattern="^(all|line|price)$"), hours: int = Query(0, ge=0, le=720), limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0)):
    base = value.board()
    since = iso(utcnow() - timedelta(hours=hours)) if hours else ""
    out = []
    for x in base:
        if not f.keep(x):
            continue
        for q in x["quotes"]:
            if f.books and q["book"] not in f.books:
                continue
            o = q["open"]
            line, price = q["line"] != o["line"] or q["line_moves"] > 0, any(o[s] is not None and q[s] is not None and q[s] != o[s] for s in ("over", "under")) or q["price_moves"] > 0
            what = "line" if line else "price" if price else None  # odds that move with the line are part of a line move
            if not what or (kind != "all" and what != kind) or q["changed_at"] < since:
                continue
            if (f.side or f.lo or f.hi) and not any(f.price(q[s]) for s in ([f.side] if f.side else ["over", "under"])):
                continue
            fo, fc = fair(o["over"], o["under"]), q["fair_over"]
            out.append({"prop_id": x["id"], "league": x["league"], "league_name": x["league_name"], "player": x["player"], "matchup": x["matchup"], "start": x["start"], "market_label": x["market_label"], "kind": what, **{k: q[k] for k in (
                "key", "book", "book_name", "line", "over", "under", "state", "seen_at", "changed_at", "open", "line_moves", "price_moves")}, "toward": ("over" if q["line"] > o["line"] else "under") if q["line"] != o["line"] else ("over" if fc > fo[0] else "under") if fo and fc and abs(fc - fo[0]) > 0.005 else None,
                "others": x["compare"]["common"]})
    out.sort(key=lambda r: r["changed_at"], reverse=True)
    n = Counter(r["kind"] for r in out)
    page = out[offset:offset + limit]
    with session() as s:
        logs: dict = {}
        for r in s.scalars(select(OddsQuote).where(OddsQuote.key.in_([r["key"] for r in page])).order_by(OddsQuote.id)):
            logs.setdefault(r.key, []).append(dict(change=r.change, line=r.line, over=r.over, under=r.under, at=iso(r.recorded_at)))
    for r in page:
        h = logs.get(r["key"], [])
        r["previous"], r["steps"] = h[-2] if len(h) > 1 else None, h
    books = Counter(r["book_name"] for r in out)
    return {"total": len(out), "line": n["line"], "price": n["price"], "by_book": books.most_common(), "rows": page, "facets": facets(base, f), "watched": sum(len(x["quotes"]) for x in base if f.scope(x))}


# ---------------------------------------------------------------- results against the lines

@router.get("/results/summary")
def results_summary(league: str = ""):
    return {"pick": track.summary("pick", league), "tracked": track.summary("tracked", league), "close_within_minutes": int(track.CLOSE_WITHIN.total_seconds() / 60)}


@router.get("/results")
def results(stage: str = Query("pick", pattern="^(pick|tracked)$"), league: str = "", market: str = "", status: str = Query("all", pattern="^(all|win|loss|push|void|pending)$"), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    with session() as s:
        q = select(PropRecord, PropResult).outerjoin(PropResult, PropResult.record_id == PropRecord.id).where(PropRecord.stage == stage)
        if league:
            q = q.where(PropRecord.league_id == league)
        if market:
            q = q.where(PropRecord.market == market)
        if status == "pending":
            q = q.where(PropResult.record_id.is_(None))
        elif status != "all":
            q = q.where(PropResult.result == status)
        n = s.scalar(select(func.count()).select_from(q.subquery()))
        rows = [track.pack(r, o) for r, o in s.execute(q.order_by(PropRecord.game_start.desc(), PropRecord.id.desc()).limit(limit).offset(offset))]
        pl = value._by_id(s, Player, [r["player_id"] for r in rows])
        names = dict(s.execute(select(Sportsbook.id, Sportsbook.name)).all())
        for r in rows:
            r["player_name"], r["book_name"] = pl[r["player_id"]].name if r["player_id"] in pl else "Unknown player", names.get(r["book"], r["book"])
    return {"total": n, "rows": rows}


# ---------------------------------------------------------------- admin

def _provider(s, pid) -> OddsProvider:
    r = s.get(OddsProvider, pid)
    if not r or pid not in PROVIDERS:
        raise HTTPException(404, "Unknown provider")
    return r


@admin_router.get("")
def overview():
    with session() as s:
        rows = {r.id: r for r in s.scalars(select(OddsProvider))}
        errs = [dict(provider=PROVIDERS[e.provider].name if e.provider in PROVIDERS else e.provider, league=e.league_id, message=e.message, at=iso(e.at)) for e in s.scalars(select(OddsError).order_by(OddsError.id.desc()).limit(40))]
        asked = {i: len(collect.book_names(s, i, collect.config(rows[i]))) for i in PROVIDERS}
        have = {i: sum(i in b.ids for b in BOOKS.values()) for i in PROVIDERS}
        day = {i: {"pulls": 0, "failed": 0, "changes": 0, "cost": 0, "ms": []} for i in PROVIDERS}
        for r in s.scalars(select(OddsPull).where(OddsPull.at > utcnow() - timedelta(hours=24))):
            if r.provider in day:
                d = day[r.provider]
                d["pulls"], d["failed"], d["changes"], d["cost"] = d["pulls"] + 1, d["failed"] + (not r.ok), d["changes"] + r.changes, d["cost"] + r.cost
                d["ms"].append(r.ms)
    out = []
    for i, p in PROVIDERS.items():
        r, c = rows[i], collect.config(rows[i])
        ms = day[i].pop("ms")
        cost = {x: p.unit_cost(len([m for m in LEAGUES[x].markets if not c["markets"] or m.key in (c["markets"].get(x) or [m.key])]), asked[i]) for x in LEAGUES if p.league(x)}
        out.append({"id": i, "name": p.name, "enabled": r.enabled, "key": vault.source(i, r), "config": c, "status": r.status, "error": r.error, "last_attempt": iso(r.last_attempt), "last_success": iso(r.last_success), "next_due": iso(r.next_due),
                    "usage": r.usage, "today_left": collect.allowance(r.usage or {}, c["monthly_cap"]), "report": r.report, "running": i in collect.busy, "unit": p.unit, "cost_per_game": cost, "per": p.per, "keyless": p.keyless, "last_day": {**day[i], "seconds": round(sum(ms) / len(ms) / 1000, 1) if ms else None},
                    "books_asked": asked[i], "books_known": have[i], "book_step": p.book_step})
    return {"providers": out, "errors": errs}


class ProviderEdit(BaseModel):
    enabled: bool | None = None
    key: str | None = Field(None, max_length=300)
    leagues: list[str] | None = Field(None, max_length=30)
    markets: dict[str, list[str]] | None = None
    poll_minutes: int | None = Field(None, ge=2, le=1440)
    monthly_cap: int | None = Field(None, ge=0, le=100_000_000)
    book_limit: int | None = Field(None, ge=1, le=60)


@admin_router.patch("/providers/{pid}")
def edit(pid: str, body: ProviderEdit):
    given = body.model_dump(exclude_unset=True)
    key = given.pop("key", None)
    if key and pid in PROVIDERS and PROVIDERS[pid].keyless:
        raise HTTPException(422, "This feed is open and takes no key")
    if key is not None:
        key = key.strip()
        if not key or not key.isascii() or any(ch.isspace() for ch in key):
            raise HTTPException(422, "The key is empty or contains spaces")
    if bad := [x for x in given.get("leagues") or [] if x not in LEAGUES or not PROVIDERS[pid].league(x)] if pid in PROVIDERS else []:
        raise HTTPException(422, f"Not covered by this provider: {', '.join(bad)}")
    if bad := [f"{k} {m}" for k, ms in (given.get("markets") or {}).items() for m in ms if k not in LEAGUES or not LEAGUES[k].market(m)]:
        raise HTTPException(422, f"Unknown markets: {', '.join(bad)}")
    with session() as s:
        r = _provider(s, pid)
        if given.get("enabled") is not None:
            r.enabled = given["enabled"]
        given.pop("enabled", None)
        if given:
            r.config = {**(r.config or {}), **given}
            r.next_due = None
    if key:
        vault.save(pid, key)
        with session() as s:
            r = _provider(s, pid)
            r.usage, r.status, r.error, r.next_due = {}, "new", None, None
    return overview()


@admin_router.delete("/providers/{pid}/key")
def forget(pid: str):
    with session() as s:
        _provider(s, pid)
    vault.save(pid, None)
    return overview()


@admin_router.post("/providers/{pid}/test")
def test(pid: str):
    """Proves the key works with the provider's cheapest call."""
    with session() as s:
        r = _provider(s, pid)
        key = vault.key(pid, r)
    if not key:
        raise HTTPException(422, "No key is set for this provider")
    try:
        u = PROVIDERS[pid].check(key)
    except ProviderError as e:
        collect.fail(pid, str(e))
        with session() as s:
            r = _provider(s, pid)
            r.status, r.error = "error", str(e)
        raise HTTPException(502, str(e))
    with session() as s:
        r = _provider(s, pid)
        r.usage, r.status, r.error, r.next_due = collect.note_usage(u, r.usage or {}), "ok", None, None
    return overview()


@admin_router.post("/providers/{pid}/refresh", status_code=202)
def refresh(pid: str):
    with session() as s:
        r = _provider(s, pid)
        if not r.enabled:
            raise HTTPException(409, "This provider is switched off")
        if not vault.key(pid, r):
            raise HTTPException(422, "No key is set for this provider")
    if pid in collect.busy:
        raise HTTPException(409, "A refresh is already running")

    def go():
        collect.run(pid, manual=True)
        value.record()
    threading.Thread(target=go, daemon=True).start()
    return {"started": True}


class BookEdit(BaseModel):
    enabled: bool


@admin_router.patch("/books/{bid}")
def book(bid: str, body: BookEdit):
    with session() as s:
        b = s.get(Sportsbook, bid)
        if not b:
            raise HTTPException(404, "Unknown sportsbook")
        b.enabled = body.enabled
    return status()["books"]
