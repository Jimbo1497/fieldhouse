"""TheRundown, version 2. Games are asked for one day at a time; each price returned costs one data point."""
from datetime import timedelta

from ...db import utcnow
from ..markets import LEAGUES
from ..maths import valid
from .base import Event, Provider, ProviderError, Pull, Quote, Usage, balanced, number, when

SPORT = {"ncaaf": 1, "nfl": 2, "mlb": 3, "nba": 4, "ncaam": 5, "nhl": 6, "wnba": 8}
HOOPS = {29: "pts", 35: "reb", 39: "ast", 38: "tpm", 93: "pra", 297: "pr", 99: "pa", 298: "ra", 34: "stl", 98: "blk", 33: "tov"}
FOOTBALL = {51: "pass_yds", 52: "pass_td", 296: "cmp", 300: "att", 960: "ints", 53: "rush_yds", 959: "car", 1654: "rush_long", 57: "rec_yds", 58: "rec", 962: "rec_long", 55: "td"}
HOCKEY = {29: "points", 39: "assists", 86: "goals", 97: "sog", 589: "saves"}
BASEBALL = {12: "hits", 72: "hr", 18: "rbi", 11: "tb", 17: "runs", 19: "so_p", 973: "outs", 1121: "er"}
MARKETS = {"Basketball": HOOPS, "Football": FOOTBALL, "Hockey": HOCKEY, "Baseball": BASEBALL}


class TheRundown(Provider):
    id, name, env = "therundown", "TheRundown", "therundown_api_key"
    base, unit = "https://therundown.io/api/v2", "data points"
    signup, docs = "https://therundown.io/pricing/api", "https://docs.therundown.io/guides/player-props"
    needs = "An API key from therundown.io on the Starter plan or higher. The free plan has game lines only, no player lines."
    limits = "Starter prices are delayed by about 60 seconds and are for your own use; commercial display needs the Pro plan. Each price returned costs one data point."
    plans = (("Free", "$0", "Game lines only: no player lines"), ("Starter", "$69 a month", "25 million data points, 60-second delay"), ("Pro", "$249 a month", "125 million data points, commercial display"), ("Ultra", "$599 a month", "Real-time prices"))
    checked = "2026-12-28"
    covers = "DraftKings, FanDuel, BetMGM, Caesars, bet365, BetRivers, Hard Rock Bet, theScore Bet, Pinnacle, Bovada and more"
    per_second = 1.0

    def league(self, lid):
        return str(SPORT[lid]) if lid in SPORT else None

    @staticmethod
    def _usage(r) -> Usage:
        a, b = number(r.headers.get("x-datapoints-used")), number(r.headers.get("x-datapoints-limit"))
        end = when(r.headers.get("x-datapoints-reset") or "")
        return Usage() if a is None or b is None else Usage(int(a), int(b), max(1, -(-int((end - utcnow()).total_seconds()) // 86400)) if end else None)

    def check(self, key):
        return self._usage(self.get("/sports/4/dates", headers={"X-TheRundown-Key": key}))

    def unit_cost(self, markets, books):
        return 2 + 2 * markets * max(1, books) * 15  # both sides for about fifteen players: an estimate that keeps the daily budget safe

    def pull(self, key, lid, books, markets, until, max_games):
        out, names = Pull(), {i: k for i, k in MARKETS[LEAGUES[lid].sport].items() if markets is None or k in markets}
        now = utcnow()
        day, last = (now - timedelta(hours=5)).date(), (until - timedelta(hours=5)).date()
        while day <= last and len(out.events) < max_games:
            try:
                r = self.get(f"/sports/{SPORT[lid]}/events/{day.isoformat()}", {"offset": 300, "market_ids": ",".join(map(str, names)), "affiliate_ids": ",".join(books), "main_line": "true"}, {"X-TheRundown-Key": key})
            except ProviderError as e:
                out.error = e
                break
            u = self._usage(r)
            out.usage, out.cost = u, out.cost + int(number(r.headers.get("x-datapoints")) or 0)
            for e in r.json().get("events") or []:
                self._event(lid, e, names, out, now, until)
            day += timedelta(days=1)
        out.offered, out.asked = len(out.events), set(names.values())
        return out

    @staticmethod
    def _event(lid, e, names, out: Pull, now, until):
        t, side = when(e.get("event_date")), {}
        for x in e.get("teams") or []:
            side["home" if x.get("is_home") else "away"] = f"{x.get('name', '')} {x.get('mascot', '')}".strip()
        if not t or not now < t <= until or len(side) != 2 or e.get("event_id") in {z.id for z in out.events}:
            return
        eid = str(e["event_id"])
        out.events.append(Event(eid, lid, side["home"], side["away"], t))
        for mk in e.get("markets") or []:
            key = names.get(mk.get("market_id"))
            if not key or mk.get("period_id") not in (0, None):
                continue
            for p in mk.get("participants") or []:
                if p.get("type") != "TYPE_PLAYER" or not p.get("name"):
                    continue
                got: dict[str, dict] = {}
                for ln in p.get("lines") or []:
                    w = str(ln.get("value") or "").split()
                    s = {"over": "over", "under": "under", "yes": "over", "no": "under"}.get(w[0].lower()) if w else None
                    line = number(w[1]) if len(w) > 1 else 0.5 if w and w[0].lower() in ("yes", "no") else None
                    if not s or line is None:
                        continue
                    for aff, pr in (ln.get("prices") or {}).items():
                        price = valid(pr.get("price"))
                        if price and pr.get("is_main_line", True):
                            x = got.setdefault(str(aff), {"lines": {}, "off": set(), "at": None})
                            x["lines"].setdefault(line, {})[s] = price
                            if pr.get("closed_at"):
                                x["off"].add(line)
                            x["at"] = max((z for z in (x["at"], when(pr.get("updated_at"))) if z), default=None)
                for aff, x in got.items():
                    line = balanced(x["lines"])
                    out.quotes.append(Quote(eid, aff, p["name"], key, line, x["lines"][line].get("over"), x["lines"][line].get("under"), line not in x["off"], x["at"]))
