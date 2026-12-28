"""SportsGameOdds, version 2. One request returns whole games with every sportsbook and market, and a game counts once."""
import math

from ...db import utcnow
from ..markets import LEAGUES, resolve
from ..maths import valid
from .base import Event, Provider, ProviderError, Pull, Quote, Usage, when


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


class SportsGameOdds(Provider):
    id, name, env = "sportsgameodds", "SportsGameOdds", "sportsgameodds_api_key"
    base, unit = "https://api.sportsgameodds.com/v2", "games"
    signup = "https://sportsgameodds.com"
    needs = "An API key from sportsgameodds.com. The free plan can be used to try it; more games and faster updates need a paid plan."
    limits = ("The plan counts one unit per game each time it is refreshed, whatever the number of markets. Which sportsbooks and how "
              "fresh the prices are depends on the plan. Opening lines come from the feed where it supplies them.")
    docs = "https://sportsgameodds.com/docs/"
    plans = (("Amateur", "$0", "2,500 games a month, 9 sportsbooks, updated every 10 minutes"), ("Rookie", "$99 a month", "100,000 games, 77 sportsbooks, every 3 minutes"), ("Pro", "$299 a month", "Unlimited games, 82 sportsbooks"))
    checked = "2026-12-28"
    covers = "DraftKings, FanDuel, BetMGM, Caesars, theScore Bet and more; bet365, Fanatics, Pinnacle, Circa and PrizePicks depend on the plan"
    per_second = 0.5

    def league(self, lid):
        return LEAGUES[lid].sgo if lid in LEAGUES else None

    def _get(self, key, path, params=None):
        return self.get(path, params, {"x-api-key": key}).json()

    def check(self, key):
        d = self._get(key, "/account/usage").get("data") or {}
        m = (d.get("rateLimits") or {}).get("per-month") or {}  # the reply also names the account holder: not kept
        a, b = _num(m.get("current-entities")), _num(m.get("max-entities"))
        return Usage(None if a is None else int(a), None if b is None else int(b))

    def unit_cost(self, markets, books):
        return 1

    def pull(self, key, lid, books, markets, until, max_games):
        out, cursor = Pull(), None
        while len(out.events) < max_games:
            q = {"leagueID": self.league(lid), "oddsAvailable": "true", "startsAfter": utcnow().isoformat() + "Z", "startsBefore": until.isoformat() + "Z",
                 "includeOpenCloseOdds": "true", "limit": min(25, max_games - len(out.events)), **({"cursor": cursor} if cursor else {})}
            try:
                d = self._get(key, "/events", q)
            except ProviderError as e:
                out.error = e
                break
            rows = d.get("data") or []
            for e in rows:
                out.cost += 1
                self._event(lid, e, markets, out)
            cursor = d.get("nextCursor")
            if not cursor or not rows:
                break
        out.offered = max(out.offered, len(out.events) + (1 if cursor else 0))
        out.asked = None if markets is None else set(markets)
        try:
            out.usage = self.check(key)
        except ProviderError:
            pass  # the lines are good; the counter is only for display and pacing
        return out

    def _event(self, lid, e, markets, out: Pull):
        st = e.get("status") or {}
        t = when(st.get("startsAt"))
        name = lambda s: (((e.get("teams") or {}).get(s) or {}).get("names") or {}).get("long")  # noqa: E731
        if not t or t <= utcnow() or st.get("started") or st.get("cancelled") or not name("home") or not name("away"):
            return
        out.events.append(Event(e["eventID"], lid, name("home"), name("away"), t))
        players = e.get("players") or {}
        pairs: dict[tuple, dict] = {}
        for o in (e.get("odds") or {}).values():
            pid = o.get("playerID") or (o.get("statEntityID") if o.get("statEntityID") in players else None)
            if not pid or o.get("periodID") != "game" or o.get("betTypeID") not in ("ou", "yn"):
                continue
            m = resolve(lid, "sgo", o.get("statID"), o.get("marketName") or "")
            if not m:
                k = f"{o.get('statID')} ({(o.get('marketName') or '').replace((players.get(pid) or {}).get('name') or '~', '').strip()})"
                out.unknown[k] = out.unknown.get(k, 0) + 1
                continue
            side = {"over": "over", "under": "under", "yes": "over", "no": "under"}.get(o.get("sideID"))
            if side and (markets is None or m.key in markets):
                pairs.setdefault((pid, m.key, o["betTypeID"]), {})[side] = o.get("byBookmaker") or {}
        done = set()
        for (pid, mk, bt), sides in sorted(pairs.items(), key=lambda x: x[0][2]):  # an over/under beats a yes/no for the same thing
            who = (players.get(pid) or {}).get("name")
            for book in {b for s in sides.values() for b in s}:
                o, u = (sides.get(s, {}).get(book) or {} for s in ("over", "under"))
                line = lambda x, k="overUnder": 0.5 if bt == "yn" else _num(x.get(k))  # noqa: E731,B023
                po, pu = valid(o.get("odds")), valid(u.get("odds"))
                lo, lu = line(o) if o else None, line(u) if u else None
                if po and pu and lo != lu:
                    pu = None  # the two sides are at different lines, so they are not one market
                ln = lo if po else lu
                if not who or ln is None or not (po or pu) or (book, pid, mk) in done:
                    continue
                done.add((book, pid, mk))
                same = line(o, "openOverUnder") if o else line(u, "openOverUnder")
                oo, ou = valid(o.get("openOdds")), valid(u.get("openOdds"))
                out.quotes.append(Quote(e["eventID"], book, who, mk, ln, po, pu, all(x.get("available", True) for x in (o, u) if x),
                                        max((x for x in (when(o.get("lastUpdatedAt") or ""), when(u.get("lastUpdatedAt") or "")) if x), default=None),
                                        same if (oo or ou) else None, oo, ou))
