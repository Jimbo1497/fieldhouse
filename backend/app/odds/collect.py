"""Pulls lines on a budget and stores every change.

Three times are kept apart: when the feed says the sportsbook last updated, when we last had the line confirmed, and when it
last changed. Only the second decides whether a line may be shown as current.
"""
import hashlib
import logging
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from ..config import settings
from ..core import registry
from ..db import session, upsert, utcnow
from ..models import Game, OddsCurrent, OddsError, OddsEvent, OddsLadder, OddsProvider, OddsPull, OddsQuote, Sportsbook
from . import vault
from .books import BOOKS, of
from .markets import LEAGUES
from .maths import implied
from .match import Matcher, person
from .providers import PROVIDERS
from .providers.base import ProviderError, Pull, Usage

log = logging.getLogger("fieldhouse.odds")
DEFAULT = {"leagues": ["nba", "nfl"], "markets": None, "poll_minutes": 10, "monthly_cap": None, "book_limit": 10}
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)  # one refresh at a time per feed
_store = threading.Lock()                                         # and one writer at a time
busy: dict[str, bool] = {}


def digest(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:20]


def setup():
    """Rows for every provider and sportsbook module. Safe to call at each start."""
    with session() as s:
        for pid, pv in PROVIDERS.items():
            if not s.get(OddsProvider, pid):
                s.add(OddsProvider(id=pid, enabled=pv.id != "kalshi" or settings().enable_kalshi, config={} if pv.keyless else {**DEFAULT, "leagues": [*DEFAULT["leagues"], "nhl"]} if pid == "propline" else dict(DEFAULT), usage={}, report={}, status="new"))
        for b in BOOKS.values():
            row = s.get(Sportsbook, b.id)
            if not row:
                s.add(Sportsbook(id=b.id, name=b.name, enabled=True, known=True))
            else:
                row.name, row.known = b.name, True


def config(row) -> dict:
    c = {**DEFAULT, **(row.config or {})}
    if PROVIDERS[row.id].keyless and "leagues" not in (row.config or {}):
        # An open feed costs nothing, so until an admin chooses it follows every league the app follows.
        c["leagues"] = [x for x in registry.enabled() if x in LEAGUES and PROVIDERS[row.id].league(x)] or c["leagues"]
    return c


def fail(pid, msg, lid=None):
    log.warning("odds %s %s: %s", pid, lid or "", msg)
    with session() as s:
        s.add(OddsError(provider=pid, league_id=lid, message=msg))
        old = s.scalars(select(OddsError.id).order_by(OddsError.id.desc()).offset(300).limit(1)).first()
        if old:
            s.execute(delete(OddsError).where(OddsError.id <= old))


def log_pull(pid, lid, began, done=None, cost=0, error=None):
    with session() as s:
        s.add(OddsPull(provider=pid, league_id=lid, ms=int((time.monotonic() - began) * 1000), ok=error is None, cost=cost, message=error, **{k: (done or {}).get(k, 0) for k in ("games", "lines", "changes")}))
        old = s.scalars(select(OddsPull.id).order_by(OddsPull.id.desc()).offset(5000).limit(1)).first()
        if old:
            s.execute(delete(OddsPull).where(OddsPull.id <= old))


# ---------------------------------------------------------------- budget

def note_usage(u: Usage, saved: dict) -> dict:
    """What the plan has left, spread evenly over the days until the month ends."""
    now, out = utcnow(), dict(saved or {})
    if u.used is not None:
        out["used"], out["limit"], out["days"] = u.used, u.limit, u.days
    if out.get("day") != now.date().isoformat():
        out["day"], out["day_start_used"] = now.date().isoformat(), out.get("used")
    if out.get("used") is not None and out.get("day_start_used") is not None and out["used"] < out["day_start_used"]:
        out["day_start_used"] = out["used"]  # the plan's month rolled over
    out["at"] = now.isoformat() + "Z"
    return out


def allowance(usage: dict, cap: int | None, *, manual=False) -> int | None:
    """Units that may still be spent today (or this month, for a refresh an admin asked for). None = unlimited."""
    if cap is not None and usage.get("days"):
        cap = cap * usage["days"] // 30  # the plan counts by the day or week, the admin's limit by the month
    limit = min([x for x in (usage.get("limit"), cap) if x is not None], default=None)
    if limit is None or usage.get("used") is None:
        return None
    left = max(0, limit - usage["used"])
    if manual:
        return left
    now = utcnow()
    month_end = (now.replace(day=1) + timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0)
    days = usage.get("days") or max(1, (month_end - now.replace(hour=0, minute=0, second=0)).days)
    start = usage["day_start_used"] if usage.get("day_start_used") is not None else usage["used"]
    return max(0, min(left, (limit - start) // days - (usage["used"] - start)))


def next_time(cost: int, left: int | None, poll: int) -> datetime:
    now = utcnow()
    night = (now + timedelta(days=1)).replace(hour=0, minute=1, second=0)
    if left is None or cost <= 0:
        return now + timedelta(minutes=poll)
    if left < 1:
        return night
    return min(night, now + timedelta(minutes=max(poll, (night - now).total_seconds() / 60 / max(1, left // cost + 1))))


# ---------------------------------------------------------------- storing

def store(pid: str, lid: str, pull: Pull, now: datetime | None = None) -> dict:
    now = now or utcnow()
    count = {"games": len(pull.events), "games_offered": pull.offered, "lines": 0, "changes": 0, "removed": 0, "games_unmatched": [], "players_unmatched": []}
    with session() as s:
        mt, games, seen_books = Matcher(s, lid), {}, set()
        for e in pull.events:
            g = mt.game(e.home, e.away, e.start)
            games[e.id] = (e, g)
            if not g:
                count["games_unmatched"].append(f"{e.away} at {e.home}")
        upsert(s, OddsEvent, [dict(provider=pid, event_id=e.id, league_id=lid, home=e.home, away=e.away, start_time=e.start, game_id=g.id if g else None, checked_at=now)
                              for e, g in games.values()])
        books, ladders = {b.id: b for b in s.scalars(select(Sportsbook))}, []
        cur = {r.key: r for i in _chunks(list(games)) for r in s.scalars(select(OddsCurrent).where(OddsCurrent.provider == pid, OddsCurrent.event_id.in_(i)))}
        touched, logs = set(), []

        def note(r, change):
            logs.append(OddsQuote(key=r.key, provider=pid, book=r.book, league_id=lid, event_id=r.event_id, player_name=r.player_name, market=r.market, change=change,
                                  line=r.line, over=r.over, under=r.under, available=r.available, book_updated_at=r.book_updated_at, recorded_at=now))
        for q in pull.quotes:
            e, g = games.get(q.event_id, (None, None))
            if not e or e.start <= now or (g and g.status in ("live", "final")):
                continue  # a price offered during play is a different product
            b = of(pid, q.book)
            bid = b.id if b else q.book[:60]
            if bid not in books:
                books[bid] = Sportsbook(id=bid, name=q.book[:80], enabled=False, known=False)
                s.add(books[bid])
            seen_books.add(bid)
            if not books[bid].enabled:
                continue
            key = digest(pid, e.id, bid, person(q.player), q.market)
            if key in touched:
                continue
            touched.add(key)
            r = cur.get(key)
            if b and not b.odds_from(pid):
                q.over = q.under = q.open_over = q.open_under = q.ladder = None  # a placeholder, not a price
            if q.ladder:
                if r and r.available and b and b.kind == "exchange":
                    _steady(q, r.line)
                ladders.append(dict(key=key, lines=[list(x) for x in q.ladder], seen_at=now))
            p = mt.player(g, q.player) if g else None
            if g and not p and q.player not in count["players_unmatched"]:
                count["players_unmatched"].append(q.player)
            prop = digest(lid, g.id, p.id, q.market) if p else digest(lid, e.home, e.away, e.start.date(), person(q.player), q.market)
            count["lines"] += 1
            if not r:
                own = q.open_line is not None
                r = OddsCurrent(key=key, prop_id=prop, provider=pid, book=bid, league_id=lid, event_id=e.id, game_id=g.id if g else None, player_id=p.id if p else None,
                                player_name=q.player[:120], market=q.market, start_time=e.start, line=q.line, over=q.over, under=q.under, available=q.available,
                                open_line=q.open_line if own else q.line, open_over=q.open_over if own else q.over, open_under=q.open_under if own else q.under,
                                open_at=None if own else now, open_source="provider" if own else "first_seen", book_updated_at=q.updated_at, seen_at=now, changed_at=now,
                                line_moves=0, price_moves=0)
                s.add(r)
                note(r, "first")
                count["changes"] += 1
                continue
            was, line, price = r.available, r.line != q.line, (r.over, r.under) != (q.over, q.under)
            r.prop_id, r.game_id, r.player_id, r.start_time = prop, g.id if g else None, p.id if p else None, e.start
            r.line, r.over, r.under, r.available, r.seen_at = q.line, q.over, q.under, q.available, now
            r.book_updated_at = q.updated_at or r.book_updated_at
            what = "line" if line else "price" if price else "removed" if was and not q.available else "returned" if q.available and not was else None
            if what:
                r.changed_at = now
                r.line_moves += what == "line"
                r.price_moves += what == "price"
                note(r, what)
                count["changes"] += 1
        # The feed answered for these games and no longer lists the line: the sportsbook took it down.
        for r in cur.values():
            if r.key not in touched and r.available and r.start_time > now and (pull.asked is None or r.market in pull.asked) and books[r.book].enabled:
                r.available, r.changed_at, r.seen_at = False, now, now
                note(r, "removed")
                count["removed"] += 1
        for b in seen_books:
            books[b].last_seen = now
        s.add_all(logs)
        upsert(s, OddsLadder, ladders)
    count["games_unmatched"], count["players_unmatched"] = count["games_unmatched"][:40], sorted(count["players_unmatched"])[:60]
    return count


def _steady(q, line):
    """An exchange has no main line of its own. Keep following the one we follow until another is clearly nearer to even, so
    that small price changes are recorded as price changes and not as line moves."""
    off = lambda x: abs(implied(x[1]) - implied(x[2])) if x[1] and x[2] else 9  # noqa: E731
    at = {x[0]: x for x in q.ladder}
    if line != q.line and line in at and q.line in at and off(at[line]) <= off(at[q.line]) + 0.12:
        _, q.over, q.under = at[line]
        q.line = line


def _chunks(x, n=400):
    return [x[i:i + n] for i in range(0, len(x), n)] or [[]]


# ---------------------------------------------------------------- running

def in_season(lid: str, days: int) -> bool:
    """False when our own schedule is loaded and shows no game in range, so nothing is spent asking."""
    with session() as s:
        if not s.scalar(select(Game.id).where(Game.league_id == lid).limit(1)):
            return True
        now = utcnow()
        return bool(s.scalar(select(Game.id).where(Game.league_id == lid, Game.start_time > now, Game.start_time < now + timedelta(days=days)).limit(1)))


def book_names(s, pid, c) -> list[str]:
    """What the feed calls the sportsbooks that are switched on, most widely used first. Where more names cost more, the list is cut."""
    on = {b.id for b in s.scalars(select(Sportsbook).where(Sportsbook.enabled))}
    names = [b.ids[pid] for b in sorted(BOOKS.values(), key=lambda b: (b.rank, b.id)) if pid in b.ids and b.id in on]
    return names[:c["book_limit"]] if PROVIDERS[pid].book_step else names


def run(pid: str, *, manual=False) -> dict:
    """One refresh of one provider. Returns the report that Settings shows."""
    pv = PROVIDERS[pid]
    with _locks[pid]:
        busy[pid] = True
        try:
            with session() as s:
                row = s.get(OddsProvider, pid)
                key, c, usage = vault.key(pid, row), config(row), dict(row.usage or {})
                names = book_names(s, pid, c)
                row.last_attempt = utcnow()
            if not key:
                return {}
            report, errors, spent, good = {}, [], 0, False
            try:
                if not pv.keyless and (usage.get("limit") is None or usage.get("day") != utcnow().date().isoformat()):
                    usage = note_usage(pv.check(key), usage)
            except ProviderError as e:
                errors.append((None, e))
            if not errors:
                for lid in c["leagues"]:
                    lg = LEAGUES.get(lid)
                    if not lg or not pv.league(lid):
                        report[lid] = {"note": f"{pv.name} has no player lines for this league"}
                        continue
                    mod = registry.get(lid)
                    days = max(1, min(mod.spec.horizon_days if mod else lg.horizon_days, 7))
                    if not in_season(lid, days):
                        report[lid] = {"note": f"No games in the next {days} days, so nothing was requested"}
                        continue
                    marks = [m.key for m in lg.markets if c["markets"] is None or m.key in (c["markets"].get(lid) or [m.key])]
                    unit = pv.unit_cost(len(marks), len(names))
                    left = allowance(usage, c["monthly_cap"], manual=manual)
                    n = 100 if left is None or (pv.per == "refresh" and left >= unit) else 0 if pv.per == "refresh" else min(100, left // unit)
                    if n < 1:
                        report[lid] = {"note": f"Skipped: one {pv.per} costs {unit} {pv.unit} and {left} are left {'this month' if manual else 'for today'}"}
                        continue
                    began = time.monotonic()
                    try:
                        pull = pv.pull(key, lid, names, marks, utcnow() + timedelta(days=days), n)
                    except ProviderError as e:
                        errors.append((lid, e))
                        report[lid] = {"error": str(e)}
                        log_pull(pid, lid, began, error=str(e))
                        if e.status in (401, 429):
                            break
                        continue
                    usage = note_usage(pull.usage, usage)
                    spent += pull.cost or (unit if pull.events else 0)
                    with _store:
                        done = store(pid, lid, pull)
                    log_pull(pid, lid, began, done, pull.cost, str(pull.error) if pull.error else None)
                    report[lid] = {**done, "unknown": dict(sorted(pull.unknown.items(), key=lambda x: -x[1])[:30]), "at": utcnow().isoformat() + "Z"}
                    if pull.events and not pull.quotes and not pull.error:
                        report[lid]["note"] = f"{pv.name} listed {len(pull.events)} games but sent no player lines. They may not be posted yet, or your plan may not include them."
                    good = True
                    if pull.error:
                        errors.append((lid, pull.error))
                        report[lid]["error"] = str(pull.error)
            for lid, e in errors:
                fail(pid, str(e), lid)
            wait = max([e.retry_after or 0 for _, e in errors], default=0)
            with session() as s:
                row = s.get(OddsProvider, pid)
                row.usage, row.report = usage, {**(row.report or {}), **report}
                row.status, row.error = ("error", str(errors[-1][1])) if errors else ("ok", None)
                if good:
                    row.last_success = utcnow()
                due = next_time(spent, allowance(usage, c["monthly_cap"]), c["poll_minutes"])
                if errors:  # do not hammer a feed that is refusing us
                    due = max(due, utcnow() + timedelta(seconds=wait, minutes=60 if any(e.status in (401, 403) for _, e in errors) else 5))
                row.next_due = due
            return report
        except Exception as e:
            log.exception("odds refresh failed for %s", pid)
            fail(pid, f"Internal error: {type(e).__name__}")
            with session() as s:
                row = s.get(OddsProvider, pid)
                row.status, row.error, row.next_due = "error", f"Internal error: {type(e).__name__}. Details are in the server log.", utcnow() + timedelta(minutes=10)
            return {}
        finally:
            busy.pop(pid, None)


def tick():
    """Called every minute by the scheduler."""
    now = utcnow()
    with session() as s:
        due = [r.id for r in s.scalars(select(OddsProvider).where(OddsProvider.enabled)) if r.id in PROVIDERS and vault.key(r.id, r) and (not r.next_due or r.next_due <= now)]
    if due:
        with ThreadPoolExecutor(len(due)) as pool:
            list(pool.map(run, due))
    from . import value
    value.record()
