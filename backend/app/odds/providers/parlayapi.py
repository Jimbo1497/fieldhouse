"""ParlayAPI, version 1. One request returns every player line of a league, one row per sportsbook and line."""
from datetime import datetime, timezone

from ...config import settings
from ...db import utcnow
from ..markets import LEAGUES
from ..maths import valid
from .base import Event, Provider, ProviderError, Pull, Quote, balanced, header_usage, number, when

HOOPS = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "tpm", "player_steals": "stl", "player_blocks": "blk", "player_turnovers": "tov", "player_pra": "pra",
         "player_points_rebounds_assists": "pra", "player_pts_rebs": "pr", "player_pts_asts": "pa", "player_rebs_asts": "ra"}
FOOTBALL = {"player_pass_yds": "pass_yds", "player_passing_yards": "pass_yds", "player_pass_yards": "pass_yds", "player_pass_tds": "pass_td", "player_passing_touchdowns": "pass_td",
            "player_pass_completions": "cmp", "player_interceptions": "ints", "player_rush_yds": "rush_yds", "player_reception_yds": "rec_yds", "player_rec_yds": "rec_yds", "player_receiving_yards": "rec_yds",
            "player_receptions": "rec", "player_anytime_td": "td", "player_longest_rec": "rec_long"}
HOCKEY = {"player_goals": "goals", "player_assists": "assists", "player_points": "points", "player_shots_on_goal": "sog", "player_saves": "saves"}
BASEBALL = {"player_hits": "hits", "player_total_bases": "tb", "player_home_runs": "hr", "player_rbis": "rbi", "player_runs": "runs", "player_strikeouts": "so_p", "player_pitcher_outs": "outs", "player_earned_runs": "er"}
MARKETS = {"Basketball": HOOPS, "Football": FOOTBALL, "Hockey": HOCKEY, "Baseball": BASEBALL}
PLAIN = (None, "", "standard")  # other pick'em rows are boosted or discounted offers, not the player's line


class ParlayAPI(Provider):
    id, name, env = "parlayapi", "ParlayAPI", "parlayapi_api_key"
    base, unit = "https://parlay-api.com/v1", "credits"
    signup, docs = "https://parlay-api.com/signup", "https://parlay-api.com/docs"
    needs = "An API key from parlay-api.com. The free plan covers a handful of updates a day."
    limits = ("Their self-serve plans are for your own internal use. Showing the data to the public needs a separate agreement with them. "
              "One league costs three credits per update.")
    plans = (("Free", "$0", "1,000 credits a month"), ("Paid", "$5 a month", "20,000 credits"), ("Paid", "$20 a month", "100,000 credits"), ("Paid", "$40 a month", "1,000,000 credits"), ("Paid", "$100 a month", "5,000,000 credits"))
    checked = "2026-12-28"
    covers = "DraftKings, FanDuel, BetMGM, Caesars, bet365, Fanatics, BetRivers, Hard Rock Bet, theScore Bet, Bovada, Underdog, PrizePicks and more"
    per, per_second, page = "refresh", 1.0, 10000

    def league(self, lid):
        lg = LEAGUES.get(lid)
        return lg.toa if lg and lg.toa and lg.sport in MARKETS else None

    @staticmethod
    def _usage(r):
        return header_usage(r, "x-requests-used", "x-requests-remaining")

    def check(self, key):
        return self._usage(self.get("/sports", headers={"X-API-Key": key}))

    def unit_cost(self, markets, books):
        return 3

    def pull(self, key, lid, books, markets, until, max_games):
        out, names = Pull(), MARKETS[LEAGUES[lid].sport]
        want = [k for k, v in names.items() if markets is None or v in markets]
        now, events, found, offset = utcnow(), {}, {}, 0
        for _ in range(10):
            try:
                r = self.get(f"/sports/{self.league(lid)}/props", {"markets": ",".join(want), "bookmakers": ",".join(books), "maxAgeSec": settings().odds_max_age_minutes * 60, "limit": self.page, "offset": offset},
                             {"X-API-Key": key})
            except ProviderError as e:
                out.error = e
                break
            out.usage, out.cost = self._usage(r), out.cost + 3
            d = r.json()
            for x in d if isinstance(d, list) else d.get("data") or []:
                self._row(lid, x, names, events, found, out, now, until)
            nxt = number(r.headers.get("x-next-offset"))
            if r.headers.get("x-result-has-more", "").lower() != "true" or nxt is None or nxt <= offset:
                break
            offset = int(nxt)
        out.events, out.offered = list(events.values()), len(events)
        out.asked = set() if out.error else {names[k] for k in want}  # a half-read board does not prove that a line was taken down
        for (eid, book, who, mk), x in found.items():
            line = balanced(x["lines"])
            p = x["lines"][line]
            out.quotes.append(Quote(eid, book, who, mk, line, p["over"], p["under"], True, x["at"], ladder=[(k, v["over"], v["under"]) for k, v in sorted(x["lines"].items())] if len(x["lines"]) > 1 else None))
        return out

    @staticmethod
    def _row(lid, x, names, events, found, out, now, until):
        t, mk, line, who, eid = when(x.get("commence_time")), names.get(x.get("market_key")), number(x.get("line")), x.get("player"), x.get("canonical_event_id")
        if x.get("market_key") and not mk:
            out.unknown[x["market_key"]] = out.unknown.get(x["market_key"], 0) + 1
        if not mk or not t or not now < t <= until or line is None or not who or not eid or not x.get("home_team") or not x.get("away_team") or (x.get("odds_type") or "").lower() not in PLAIN or x.get("period") not in (None, "", "game", "full_game"):
            return
        over, under = valid(x.get("over_price")), valid(x.get("under_price"))
        if not over and not under:
            return
        events.setdefault(eid, Event(str(eid), lid, x["home_team"], x["away_team"], t))
        ms = number(x.get("last_update"))
        at = datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None, microsecond=0) if ms else None
        f = found.setdefault((str(eid), x.get("bookmaker"), who, mk), {"lines": {}, "at": None})
        f["lines"][line] = {"over": over, "under": under}
        f["at"] = max((z for z in (f["at"], at) if z), default=None)

