"""PropLine, version 1. One request returns every upcoming game of a league with its player lines."""
import re

from ...config import settings
from ...db import utcnow
from ..markets import LEAGUES, resolve
from ..maths import valid
from .base import Event, Provider, Pull, Quote, balanced, header_usage, number, when

RENAMED = {"goalie_saves": "player_total_saves", "anytime_goal_scorer": "player_goal_scorer_anytime", "batter_runs": "batter_runs_scored"}  # theirs -> The Odds API's name
THEIRS = {v: k for k, v in RENAMED.items()}


class PropLine(Provider):
    id, name, env = "propline", "PropLine", "propline_api_key"
    base, unit = "https://api.prop-line.com/v1", "requests"
    signup, docs = "https://prop-line.com", "https://prop-line.com/docs"
    needs = "An API key from prop-line.com. The free plan needs no card and is enough for an update every ten minutes in two leagues."
    limits = "The allowance is counted per day and resets at midnight UTC. PrizePicks and other pick'em apps publish a line but no odds of their own."
    plans = (("Free", "$0", "1,000 requests a day, no card"), ("Hobby", "$9 a month", "5,000 requests a day"), ("Higher plans", "from $39 a month", "adds Caesars, bet365 and Circa"))
    checked = "2026-12-28"
    covers = "DraftKings, FanDuel, BetMGM, BetRivers, Fanatics, Hard Rock Bet, theScore Bet, Pinnacle, Bovada, Underdog, PrizePicks and more. Caesars and bet365 need a plan of $39 a month or more"
    per, per_second = "refresh", 2.0

    def league(self, lid):
        lg = LEAGUES.get(lid)
        return lg.toa if lg and lg.toa and lg.sport != "Tennis" else None

    @staticmethod
    def _usage(r):
        return header_usage(r, "x-daily-used", "x-daily-remaining", 1)

    def check(self, key):
        return self._usage(self.get("/sports", headers={"X-API-Key": key}))

    def unit_cost(self, markets, books):
        return 1

    def pull(self, key, lid, books, markets, until, max_games):
        out = Pull()
        ask = [m for m in LEAGUES[lid].markets if m.toa and (markets is None or m.key in markets)]
        r = self.get(f"/sports/{self.league(lid)}/odds", {"markets": ",".join(THEIRS.get(m.toa, m.toa) for m in ask), "bookmakers": ",".join(books), "includeFees": "true",
                                                         "max_age": settings().odds_max_age_minutes * 60}, {"X-API-Key": key})
        out.usage, out.cost, now = self._usage(r), 1, utcnow()
        missing = {RENAMED.get(x, x) for x in re.split(r"[,\s]+", r.headers.get("x-propline-missing-markets", "")) if x}
        out.asked = {m.key for m in ask if m.toa not in missing}
        d = r.json()
        for e in d if isinstance(d, list) else []:
            t = when(e.get("commence_time"))
            if not t or not now < t <= until or not e.get("home_team") or not e.get("away_team"):
                continue
            eid = str(e["id"])
            out.events.append(Event(eid, lid, e["home_team"], e["away_team"], t))
            for b in e.get("bookmakers") or []:
                self._book(lid, eid, b, out)
        out.offered = len(out.events)
        return out

    @staticmethod
    def _book(lid, eid, b, out: Pull):
        found: dict[tuple, dict] = {}
        for mk in b.get("markets") or []:
            m = resolve(lid, "toa", RENAMED.get(mk.get("key"), mk.get("key")))
            if not m:
                out.unknown[str(mk.get("key"))] = out.unknown.get(str(mk.get("key")), 0) + 1
                continue
            for o in mk.get("outcomes") or []:
                name, who, line, price = str(o.get("name") or ""), o.get("description"), number(o.get("point")), valid(o.get("price"))
                side, plus = {"over": "over", "under": "under", "yes": "over", "no": "under"}.get(name.lower()), re.match(r"(\d+)\+", name)
                if line is None and plus:
                    side, line = "over", int(plus[1]) - 0.5  # "3+" is over 2.5
                elif line is None and side and name.lower() in ("yes", "no"):
                    line = 0.5
                elif line is None and not side and m.key in ("td", "goals") and name:
                    side, who, line = "over", who or name, 0.5  # an anytime scorer listed by name
                if not side or not who or line is None or not price or re.search(r"\bD/ST$|\bDefense$", who):  # a team defence is not a player
                    continue
                x = found.setdefault((who, m.key), {"lines": {}, "main": set(), "off": set(), "at": None})
                x["lines"].setdefault(line, {})[side] = price
                if (o.get("line_type") or mk.get("line_type") or "main") == "main":
                    x["main"].add(line)
                if mk.get("suspended_at"):
                    x["off"].add(line)
                x["at"] = max((z for z in (x["at"], when(mk.get("last_update"))) if z), default=None)
        for (who, key), x in found.items():
            line = balanced({k: v for k, v in x["lines"].items() if k in x["main"]} or {k: v for k, v in x["lines"].items() if len(v) == 2})
            if line is None:
                continue  # only one-sided milestones: no main line to compare
            p = x["lines"][line]
            out.quotes.append(Quote(eid, b.get("key"), who, key, line, p.get("over"), p.get("under"), line not in x["off"], x["at"],
                                    ladder=[(k, v.get("over"), v.get("under")) for k, v in sorted(x["lines"].items())] if len(x["lines"]) > 1 else None))
