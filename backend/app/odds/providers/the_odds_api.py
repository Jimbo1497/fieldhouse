"""The Odds API, version 4. Player lines are served one game at a time; each market returned costs one credit per game
for every ten sportsbooks asked for."""
import re

from ...db import utcnow
from ..markets import LEAGUES, resolve
from ..maths import valid
from .base import Event, Provider, ProviderError, Pull, Quote, Usage, when


class TheOddsAPI(Provider):
    id, name, env = "the_odds_api", "The Odds API", "the_odds_api_key"
    base, unit = "https://api.the-odds-api.com/v4", "credits"
    signup = "https://the-odds-api.com"
    needs = "An API key from the-odds-api.com. The free plan can be used to try it; regular updates need a paid plan."
    limits = ("Player lines cost one credit per market per game, so the free allowance covers only a few games a day. "
              "Opening lines and line history before this app first saw a line are sold separately and are not used here. "
              "No player lines for tennis or golf. Fanatics and Caesars need a paid plan, and every ten sportsbooks asked for cost the full price again.")
    docs = "https://the-odds-api.com/liveapi/guides/v4/"
    plans = (("Free", "$0", "500 credits a month"), ("20K", "$30 a month", "20,000 credits"), ("100K", "$59 a month", "100,000 credits"), ("5M", "$119 a month", "5 million credits"), ("15M", "$249 a month", "15 million credits"))
    checked, book_step = "2026-12-28", 10
    covers = "DraftKings, FanDuel, BetMGM, Caesars, theScore Bet, Fanatics, BetRivers, Hard Rock Bet, Bovada, Pinnacle, Underdog, PrizePicks and more"

    def league(self, lid):
        return LEAGUES[lid].toa if lid in LEAGUES else None

    @staticmethod
    def _usage(r) -> Usage:
        try:
            left, used = int(float(r.headers["x-requests-remaining"])), int(float(r.headers["x-requests-used"]))
            return Usage(used, used + left)
        except (KeyError, ValueError):
            return Usage()

    def check(self, key):
        return self._usage(self.get("/sports", {"apiKey": key}))

    def unit_cost(self, markets, books):
        return markets * max(1, -(-books // 10))

    def pull(self, key, lid, books, markets, until, max_games):
        sport, out = self.league(lid), Pull()
        r = self.get(f"/sports/{sport}/events", {"apiKey": key, "dateFormat": "iso"})
        out.usage = self._usage(r)
        now, evs = utcnow(), []
        for e in r.json():
            t = when(e.get("commence_time"))
            if t and now < t <= until and e.get("home_team") and e.get("away_team"):
                evs.append(Event(e["id"], lid, e["home_team"], e["away_team"], t))
        evs.sort(key=lambda e: e.start)
        out.offered = len(evs)
        ask = [m.toa for m in LEAGUES[lid].markets if m.toa and (markets is None or m.key in markets)]
        books = list(books)
        for e in evs[:max_games]:
            for _ in range(3):
                try:
                    r = self.get(f"/sports/{sport}/events/{e.id}/odds", {"apiKey": key, "bookmakers": ",".join(books), "markets": ",".join(ask),
                                                                         "oddsFormat": "american", "dateFormat": "iso"})
                    break
                except ProviderError as x:
                    # One name the plan or sport does not know fails the whole request. Drop what the reply names and retry.
                    bad = [n for n in ask + books if x.status == 422 and re.search(rf"\b{re.escape(n)}\b", x.body)]
                    if not bad or len(bad) == len(ask) + len(books):
                        out.error = x
                        return self._done(out, lid, ask)
                    for n in bad:
                        out.unknown[n] = out.unknown.get(n, 0) + 1
                    ask, books = [n for n in ask if n not in bad], [n for n in books if n not in bad]
                    if not ask or not books:
                        out.error = x
                        return self._done(out, lid, ask)
            else:
                break
            u = self._usage(r)
            if u.limit is not None:
                out.cost += max(0, u.used - (out.usage.used or 0)) if out.usage.used is not None else 0
                out.usage = u
            d = r.json()
            start = when(d.get("commence_time")) or e.start
            out.events.append(Event(e.id, lid, e.home, e.away, start))
            out.quotes += self._parse(lid, d, out.unknown)
        return self._done(out, lid, ask)

    def _done(self, out, lid, ask):
        out.asked = {m.key for m in LEAGUES[lid].markets if m.toa in ask}
        return out

    @staticmethod
    def _parse(lid: str, d: dict, unknown: dict) -> list[Quote]:
        out = []
        for b in d.get("bookmakers", []):
            for mk in b.get("markets", []):
                m = resolve(lid, "toa", mk.get("key"))
                if not m:
                    unknown[mk.get("key", "?")] = unknown.get(mk.get("key", "?"), 0) + 1
                    continue
                seen: dict[tuple, dict] = {}
                for o in mk.get("outcomes", []):
                    side = {"Over": "over", "Under": "under", "Yes": "over", "No": "under"}.get(o.get("name"))
                    price, who = valid(o.get("price")), o.get("description")
                    if o.get("point") is not None:
                        line = float(o["point"])
                    elif o.get("name") in ("Yes", "No"):
                        line = 0.5  # "to score" means one or more
                    else:
                        continue
                    if side and price and who:
                        seen.setdefault((who, line), {})[side] = price
                best: dict[str, tuple] = {}
                for (who, line), p in seen.items():  # several lines for one player: the main one is the most balanced
                    bal = abs(1 / _dec(p["over"]) - 1 / _dec(p["under"])) if len(p) == 2 else 9
                    if who not in best or bal < best[who][0]:
                        best[who] = (bal, line, p)
                for who, (_, line, p) in best.items():
                    out.append(Quote(d["id"], b["key"], who, m.key, line, p.get("over"), p.get("under"), True, when(mk.get("last_update") or b.get("last_update"))))
        return out


def _dec(a):
    from ..maths import decimal
    return decimal(a)
