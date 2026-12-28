"""Kalshi, a federally regulated US exchange, through its own public market data. No key and no charge.

It is an exchange, not a sportsbook: people trade yes/no contracts such as "20+ points" that pay $1. Buying yes at 52 cents
is the over 19.5, buying no is the under. The prices shown are what a buyer pays now, trading fee included, turned into odds.
"""
import re
from datetime import datetime

from sqlalchemy import select

from ...db import session, utcnow
from ...models import Game, Team
from .. import maths
from .base import Event, Provider, ProviderError, Pull, Quote, Usage, balanced, number

SERIES = {
    "nba": {"pts": "KXNBAPTS", "reb": "KXNBAREB", "ast": "KXNBAAST", "tpm": "KXNBA3PT", "pra": "KXNBAPRA", "pr": "KXNBAPR", "pa": "KXNBAPA", "ra": "KXNBARA", "stl": "KXNBASTL", "blk": "KXNBABLK"},
    "nfl": {"pass_yds": "KXNFLPASSYDS", "rush_yds": "KXNFLRSHYDS", "rec_yds": "KXNFLRECYDS", "rec": "KXNFLREC", "td": "KXNFLTD", "pass_td": "KXNFLPASSTDS", "cmp": "KXNFLPASSCOMP", "att": "KXNFLPASSATT",
            "car": "KXNFLRSHATT", "ints": "KXNFLPASSINT", "rec_long": "KXNFLLONGREC", "rush_long": "KXNFLLONGRSH"},
    "nhl": {"points": "KXNHLPTS", "goals": "KXNHLGOAL", "assists": "KXNHLAST", "saves": "KXNHLSAVES"},
    "wnba": {"pts": "KXWNBAPTS", "reb": "KXWNBAREB", "ast": "KXWNBAAST", "tpm": "KXWNBA3PT"},
}
# Kalshi's team codes where they differ from ours.
CODES = {"nba": {"GSW": "GS", "NOP": "NO", "NYK": "NY", "SAS": "SA", "UTA": "UTAH", "WAS": "WSH", "PHO": "PHX", "BRK": "BKN"},
         "nfl": {"LAR": "LA", "JAC": "JAX", "WSH": "WAS", "ARZ": "ARI"},
         "nhl": {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "WAS": "WSH", "MON": "MTL", "CLB": "CBJ", "UTAH": "UTA"},
         "wnba": {"GSV": "GS", "LAS": "LA", "LVA": "LV", "NYL": "NY", "WAS": "WSH", "PHO": "PHX", "CONN": "CON"}}
FEE = 0.07


def odds(cents: str | float | None) -> int | None:
    """Price of a $1 contract, plus the trading fee of 7% x price x (1 - price), as American odds."""
    p = number(cents)
    if p is None or not 0 < p < 1:
        return None  # 0 or 1 dollar means nobody is offering
    cost = p + FEE * p * (1 - p)
    return maths.valid(maths.american(1 / cost)) if cost < 0.995 else None


class Kalshi(Provider):
    id, name, env = "kalshi", "Kalshi", ""
    base, unit = "https://external-api-read.kalshi.com/trade-api/v2", "requests"
    signup, docs = "https://kalshi.com", "https://docs.kalshi.com/getting_started/quick_start_market_data"
    needs = "Nothing. Kalshi publishes its market data openly, so this feed works without an account."
    limits = ("An exchange, not a sportsbook. Lines sit at round thresholds such as 20+ points, and a price can be thin when few people trade. "
              "Odds shown include Kalshi's trading fee. Not available to residents of every state.")
    plans = (("Public market data", "Free", "No key; requests are paced to stay inside the open limit"),)
    checked, covers = "2026-12-28", "Kalshi itself"
    keyless, per, per_second, wait_limit = True, "refresh", 0.3, 15.0

    def league(self, lid):
        return lid if lid in SERIES else None

    def check(self, key):
        self.get("/markets", {"series_ticker": "KXNBAPTS", "status": "open", "limit": 1})
        return Usage()

    def unit_cost(self, markets, books):
        return markets

    def _schedule(self, lid, until):
        with session() as s:
            teams = {t.id: t for t in s.scalars(select(Team).where(Team.league_id == lid))}
            now = utcnow()
            games = list(s.scalars(select(Game).where(Game.league_id == lid, Game.start_time > now, Game.start_time <= until)))
        alias = {}
        for t in teams.values():
            alias[t.abbr.upper()] = t.id
        for theirs, ours in CODES.get(lid, {}).items():
            if ours in alias:
                alias.setdefault(theirs, alias[ours])
        return teams, games, alias

    def pull(self, key, lid, books, markets, until, max_games):
        out, asked = Pull(), set()
        teams, games, alias = self._schedule(lid, until)
        pair = {(g.game_date, g.away_id, g.home_id): g for g in games}
        events: dict[str, Event | None] = {}
        rows: dict[tuple, dict] = {}
        for mk, series in SERIES[lid].items():
            if markets is not None and mk not in markets:
                continue
            try:
                found = self._series(series, out)
            except ProviderError as e:
                out.error = e
                break
            asked.add(mk)
            for m in found:
                code = m.get("event_ticker", "").split("-", 1)[-1]
                if code not in events:
                    events[code] = self._event(code, lid, teams, pair, alias)
                    if not events[code]:
                        out.unknown[code] = out.unknown.get(code, 0) + 1
                e, line = events[code], number(m.get("floor_strike"))
                who = (m.get("yes_sub_title") or "").split(":")[0].strip()
                if not e or not who or who.endswith("D/ST") or line is None or line % 1 != 0.5 or m.get("status") != "active":
                    continue
                o, u = odds(m.get("yes_ask_dollars")), odds(m.get("no_ask_dollars"))
                if o or u:
                    rows.setdefault((e.id, who, mk), {})[line] = {"over": o, "under": u}
        out.events = [e for e in events.values() if e]
        out.offered, out.asked = len(events), asked
        for (eid, who, mk), lines in rows.items():
            # A touchdown market means one or more. Elsewhere, a line needs a price on both sides to be anyone's main line.
            both = {0.5: lines[0.5]} if mk == "td" and 0.5 in lines else {} if mk == "td" else {x: p for x, p in lines.items() if p["over"] and p["under"]}
            line = balanced(both)
            if line is not None:
                out.quotes.append(Quote(eid, "kalshi", who, mk, line, both[line]["over"], both[line]["under"], ladder=[(x, lines[x]["over"], lines[x]["under"]) for x in sorted(lines)]))
        return out

    def _series(self, series, out) -> list[dict]:
        rows, cursor = [], None
        for _ in range(10):
            d = self.get("/markets", {"series_ticker": series, "status": "open", "limit": 1000, **({"cursor": cursor} if cursor else {})}).json()
            out.cost += 1
            rows += d.get("markets") or []
            cursor = d.get("cursor")
            if not cursor:
                break
        return rows

    @staticmethod
    def _event(code, lid, teams, pair, alias) -> Event | None:
        """26DEC28CLEBOS is Cleveland at Boston on 28 December. Only a split naming a game in our own schedule on that day counts."""
        x = re.match(r"(\d{2}[A-Z]{3}\d{2})([A-Z]+)", code)
        if not x:
            return None
        day, tail = datetime.strptime(x[1].title(), "%y%b%d").date().isoformat(), x[2]
        hits = {(a, h) for i in range(2, len(tail) - 1) if (a := alias.get(tail[:i])) and (h := alias.get(tail[i:]))}
        g = [pair[day, a, h] for a, h in hits if (day, a, h) in pair]
        return Event(f"{lid}:{code}", lid, teams[g[0].home_id].name, teams[g[0].away_id].name, g[0].start_time) if len(g) == 1 else None
