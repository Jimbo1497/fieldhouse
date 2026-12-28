"""Each odds feed against a stand-in that answers in the shape its documentation gives. Prices are invented for the tests."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import httpx
import pytest

from app.config import ROOT
from app.db import session, utcnow
from app.models import Game, OddsCurrent, OddsLadder, Player, Sportsbook
from app.odds import analysis, collect, maths, value
from app.odds.books import BOOKS, of
from app.odds.markets import LEAGUES
from app.odds.match import person
from app.odds.providers import PROVIDERS, kalshi
from app.odds.providers.base import Event, ProviderError, Pull, Quote, Usage, balanced
from conftest import ADMIN

KEY = "another-key-that-must-not-leak"
SOON = utcnow() + timedelta(hours=5)
iso = lambda t: t.isoformat() + "Z"  # noqa: E731


@pytest.fixture
def wire(monkeypatch):
    """wire(provider id, handler) -> the calls it received"""
    def go(pid, fn):
        calls = []

        def h(r):
            calls.append(r)
            return fn(r)
        monkeypatch.setattr(PROVIDERS[pid], "transport", httpx.MockTransport(h))
        monkeypatch.setattr(PROVIDERS[pid], "per_second", 1e6)
        return calls
    return go


def pull(pid, lid="nba", books=("draftkings",), markets=None, days=2):
    return PROVIDERS[pid].pull(KEY, lid, list(books), markets, utcnow() + timedelta(days=days), 100)


def by(p):
    return {(q.book, q.player, q.market): q for q in p.quotes}


# ---------------------------------------------------------------- the registry

def test_every_feed_names_each_sportsbook_once():
    for pid in PROVIDERS:
        names = [b.ids[pid] for b in BOOKS.values() if pid in b.ids]
        assert names and len(names) == len(set(names)), pid
    assert set().union(*(b.ids for b in BOOKS.values())) <= set(PROVIDERS)
    want = {"draftkings", "fanduel", "betmgm", "caesars", "espnbet", "bet365", "fanatics", "betrivers", "hardrockbet", "pinnacle", "bovada", "underdog", "prizepicks"}
    assert want <= set(BOOKS) and len({b.mark for b in BOOKS.values()}) == len(BOOKS) and all(len(BOOKS[b].ids) >= 2 for b in want)
    assert of("the_odds_api", "williamhill_us").id == "caesars" and of("therundown", "24").id == "espnbet" and of("propline", "nope") is None


def test_every_feed_says_what_it_costs():
    for p in PROVIDERS.values():
        assert p.plans and p.needs and p.limits and p.docs.startswith("https://") and p.checked
        assert p.keyless or (p.env.upper() in (ROOT / ".env.example").read_text() and p.name in (ROOT / "README.md").read_text())


def test_main_line_is_the_balanced_one():
    assert balanced({19.5: {"over": -300, "under": 240}, 24.5: {"over": -110, "under": -110}, 29.5: {"over": 260, "under": -340}}) == 24.5
    assert balanced({19.5: {"over": -110}, 24.5: {"over": -200, "under": 160}}) == 24.5 and balanced({}) is None


# ---------------------------------------------------------------- Kalshi

def market(code, who, n, yes, no, series="KXNBAPTS", status="active", unit="points"):
    return {"ticker": f"{series}-{code}-X-{n}", "event_ticker": f"{series}-{code}", "title": f"{who}: {n}+ {unit}", "yes_sub_title": f"{who}: {n}+", "floor_strike": n - 0.5, "status": status,
            "yes_ask_dollars": yes, "no_ask_dollars": no, "yes_bid_dollars": "0.1", "no_bid_dollars": "0.1"}


@pytest.fixture
def schedule(monkeypatch):
    code = lambda t: t.strftime("%y%b%d").upper()  # noqa: E731
    day = datetime(2031, 1, 5)
    teams = {i: N(id=i, abbr=a, name=n) for i, a, n in (("gs", "GS", "Golden State Warriors"), ("phx", "PHX", "Phoenix Suns"), ("no", "NO", "New Orleans Pelicans"), ("la", "LA", "Los Angeles Rams"), ("lac", "LAC", "LA Clippers"))}
    games = [N(game_date="2031-01-05", away_id="gs", home_id="phx", start_time=SOON), N(game_date="2031-01-05", away_id="no", home_id="lac", start_time=SOON)]
    monkeypatch.setattr(kalshi.Kalshi, "_schedule", lambda self, lid, until: (teams, games, {"GS": "gs", "GSW": "gs", "PHX": "phx", "NOP": "no", "NO": "no", "LA": "la", "LAC": "lac"}))
    return code(day)


def test_kalshi_reads_thresholds_as_lines(wire, schedule):
    d = schedule
    rows = [market(d + "GSWPHX", "Stephen Curry", 25, "0.7000", "0.3300"), market(d + "GSWPHX", "Stephen Curry", 30, "0.4900", "0.5300"), market(d + "GSWPHX", "Stephen Curry", 40, "0.0600", "1.0000"),
            market(d + "NOPLAC", "Zion Williamson", 25, "0.5000", "0.5200"), market(d + "NOPLAC", "Closed Player", 25, "0.5", "0.5", status="closed"), market(d + "DALMIA", "Someone Else", 25, "0.5", "0.5")]
    calls = wire("kalshi", lambda r: httpx.Response(200, json={"markets": rows if r.url.params["series_ticker"] == "KXNBAPTS" else [], "cursor": ""}))
    p = pull("kalshi", markets=["pts", "reb"])
    assert len(calls) == 2 == p.cost and p.asked == {"pts", "reb"} and {e.home for e in p.events} == {"Phoenix Suns", "LA Clippers"} and d + "DALMIA" in p.unknown
    q = by(p)["kalshi", "Stephen Curry", "pts"]
    assert q.line == 29.5 and [x[0] for x in q.ladder] == [24.5, 29.5, 39.5] and q.ladder[2][2] is None  # a dollar means nobody is offering
    assert (q.over, q.under) == (kalshi.odds("0.49"), kalshi.odds("0.53")) and len(p.quotes) == 2
    assert all("authorization" not in {k.lower() for k in c.headers} and KEY not in str(c.url) + str(c.headers) for c in calls)


def test_kalshi_prices_include_the_fee():
    # 50 cents plus 7% x 0.5 x 0.5 = 51.75 cents for a dollar
    assert kalshi.odds("0.5000") == maths.american(1 / 0.5175) == -107
    assert kalshi.odds("0.0000") is None and kalshi.odds("1.0000") is None and kalshi.odds(None) is None and kalshi.odds("x") is None


def test_kalshi_touchdowns_mean_one_or_more(wire, schedule):
    rows = [market(schedule + "GSWPHX", "A Back", n, y, z, "KXNFLTD") for n, y, z in ((1, "0.3000", "0.7300"), (2, "0.0600", "0.9600"))] + [market(schedule + "GSWPHX", "B Back", 2, "0.5000", "0.5200", "KXNFLTD"), market(schedule + "GSWPHX", "GSW D/ST", 1, "0.1", "0.93", "KXNFLTD")]
    wire("kalshi", lambda r: httpx.Response(200, json={"markets": rows, "cursor": ""}))
    p = pull("kalshi", "nfl", markets=["td"])
    assert [(q.player, q.line) for q in p.quotes] == [("A Back", 0.5)]


def test_a_short_wait_is_waited_out_and_a_long_one_reported(wire, monkeypatch):
    import app.odds.providers.base as base
    slept, n = [], []
    monkeypatch.setattr(base.time, "sleep", slept.append)

    def h(r):
        n.append(1)
        return httpx.Response(429, headers={"x-ratelimit-reset": "2.8"}, json={}) if len(n) < 3 else httpx.Response(200, json={"markets": []})
    wire("kalshi", h)
    PROVIDERS["kalshi"].check("")
    PROVIDERS["kalshi"]._next = 0
    assert len(n) == 3 and max(slept) > 2.8
    wire("kalshi", lambda r: httpx.Response(429, headers={"x-ratelimit-reset": "600"}, json={}))
    with pytest.raises(ProviderError) as e:
        PROVIDERS["kalshi"].check("")
    assert e.value.status == 429


# ---------------------------------------------------------------- PropLine

def test_propline(wire):
    o = lambda name, price, point=None, who="Jayson Tatum", **k: {"name": name, "description": who, "price": price, "point": point, **k}  # noqa: E731
    mk = lambda key, outs, **k: {"key": key, "last_update": iso(utcnow()), "suspended_at": None, "line_type": "main", "outcomes": outs, **k}  # noqa: E731
    body = [{"id": 77, "commence_time": iso(SOON), "home_team": "Boston Celtics", "away_team": "Miami Heat", "bookmakers": [
        {"key": "draftkings", "markets": [mk("player_points", [o("Over", -115, 27.5), o("Under", -105, 27.5)]), mk("player_points", [o("Over", 150, 30.5), o("Under", -180, 30.5)], line_type="alternate"),
                                         mk("player_points", [o("25+", -200)], line_type="milestone"), mk("player_rebounds", [o("Over", -110, 8.5), o("Under", -110, 8.5)], suspended_at=iso(utcnow())), mk("player_dunks", [o("Over", -110, 1.5)])]},
        {"key": "prizepicks", "markets": [mk("player_points", [o("Over", 100, 26.5), o("Under", 100, 26.5)])]}]},
        {"id": 78, "commence_time": iso(utcnow() - timedelta(hours=1)), "home_team": "A", "away_team": "B", "bookmakers": []}]
    h = {"X-Daily-Limit": "1000", "X-Daily-Used": "40", "X-Daily-Remaining": "960", "X-PropLine-Missing-Markets": "player_points_rebounds"}
    calls = wire("propline", lambda r: httpx.Response(200, headers=h, json=body))
    p = pull("propline", books=["draftkings", "prizepicks"])
    r = calls[0]
    assert len(calls) == 1 and r.headers["x-api-key"] == KEY and KEY not in str(r.url) and r.url.path.endswith("/sports/basketball_nba/odds") and r.url.params["bookmakers"] == "draftkings,prizepicks"
    assert (p.usage.used, p.usage.limit, p.usage.days) == (40, 1000, 1) and "pr" not in p.asked and "pts" in p.asked and p.unknown == {"player_dunks": 1} and len(p.events) == 1
    q = by(p)["draftkings", "Jayson Tatum", "pts"]
    assert (q.line, q.over, q.under, q.available) == (27.5, -115, -105, True) and [x[0] for x in q.ladder] == [24.5, 27.5, 30.5]
    assert not by(p)["draftkings", "Jayson Tatum", "reb"].available  # taken off the board


def test_propline_scorers_listed_by_name(wire):
    td = {"key": "player_anytime_td", "last_update": iso(utcnow()), "line_type": "main", "outcomes": [{"name": "Derrick Henry", "description": None, "price": -150, "point": None}, {"name": "Yes", "description": "Zay Flowers", "price": 170, "point": None}]}
    wire("propline", lambda r: httpx.Response(200, json=[{"id": 1, "commence_time": iso(SOON), "home_team": "H", "away_team": "A", "bookmakers": [{"key": "fanduel", "markets": [td]}]}]))
    assert {(q.player, q.line, q.over, q.under) for q in pull("propline", "nfl").quotes} == {("Derrick Henry", 0.5, -150, None), ("Zay Flowers", 0.5, 170, None)}


# ---------------------------------------------------------------- ParlayAPI

def test_parlayapi(wire):
    row = lambda book, line, o, u, key="player_points", **k: {"bookmaker": book, "player": "Jayson Tatum", "market_key": key, "line": line, "over_price": o, "under_price": u, "home_team": "Boston Celtics", "away_team": "Miami Heat",  # noqa: E731
                                                            "canonical_event_id": "ee78", "commence_time": iso(SOON), "last_update": int(datetime.now(timezone.utc).timestamp() * 1000), "age_seconds": 3, **k}
    pages = [[row("draftkings", 27.5, -115, -105), row("draftkings", 34.5, 400, -600), row("prizepicks", 27.5, -100, -100), row("prizepicks", 22.5, 100, 100, odds_type="goblin")],
             [row("draftkings", 9.5, -110, -110, "player_pts_rebs"), row("fanduel", 27.5, -110, None), row("draftkings", 3, -110, -110, "player_dunks"), row("draftkings", 13.5, -110, -110, period="1h")]]

    def h(r):
        i = int(r.url.params["offset"]) // 10000
        return httpx.Response(200, headers={"x-requests-used": str(3 * i + 3), "x-requests-remaining": str(997 - 3 * i), "x-result-has-more": "true" if i == 0 else "false", "x-next-offset": "10000"}, json=pages[i])
    calls = wire("parlayapi", h)
    p = pull("parlayapi")
    assert len(calls) == 2 and p.cost == 6 and calls[0].headers["x-api-key"] == KEY and KEY not in str(calls[0].url) and (p.usage.used, p.usage.limit) == (6, 1000)
    x = by(p)
    q = x["draftkings", "Jayson Tatum", "pts"]
    assert (q.line, q.over, len(q.ladder)) == (27.5, -115, 2) and x["fanduel", "Jayson Tatum", "pts"].under is None and x["draftkings", "Jayson Tatum", "pr"].line == 9.5
    assert (x["prizepicks", "Jayson Tatum", "pts"].line, len(p.quotes), len(p.events), p.unknown) == (27.5, 4, 1, {"player_dunks": 1})
    assert q.updated_at and abs((q.updated_at - utcnow()).total_seconds()) < 5


def test_a_half_read_board_takes_nothing_down(wire):
    def h(r):
        return httpx.Response(200, headers={"x-result-has-more": "true", "x-next-offset": "10000"}, json=[]) if r.url.params["offset"] == "0" else httpx.Response(403, json={"error": "OUT_OF_USAGE_CREDITS"})
    wire("parlayapi", h)
    p = pull("parlayapi")
    assert p.error.status == 403 and p.asked == set()


# ---------------------------------------------------------------- TheRundown

def test_therundown(wire):
    pr = lambda v, **k: {"price": v, "is_main_line": True, "updated_at": iso(utcnow()), **k}  # noqa: E731
    ln = lambda v, **p: {"value": v, "prices": {k[1:]: x for k, x in p.items()}}  # noqa: E731
    ev = {"event_id": "abc", "event_date": iso(SOON), "teams": [{"name": "Boston", "mascot": "Celtics", "is_home": True}, {"name": "Miami", "mascot": "Heat", "is_away": True, "is_home": False}], "markets": [
        {"market_id": 29, "name": "player points", "period_id": 0, "participants": [{"id": 1, "name": "Jayson Tatum", "type": "TYPE_PLAYER", "lines": [
            ln("Over 27.5", _19=pr(-115), _23=pr(-112)), ln("Under 27.5", _19=pr(-105), _23=pr(-108, closed_at=iso(utcnow()))), ln("Over 30.5", _19=pr(200, is_main_line=False)), ln("Over 28.5", _22=pr(0.0001))]}]},
        {"market_id": 1, "participants": [{"name": "Boston Celtics", "type": "TYPE_TEAM", "lines": []}]}]}
    h = {"X-Datapoints": "6", "X-Datapoints-Used": "106", "X-Datapoints-Limit": "25000000", "X-Datapoints-Reset": iso(utcnow() + timedelta(days=9, hours=1)), "X-Datapoints-Period": "monthly"}
    calls = wire("therundown", lambda r: httpx.Response(200, headers=h, json={"events": [ev]}))
    p = pull("therundown", books=["19", "22", "23"], days=1)
    assert calls[0].headers["x-therundown-key"] == KEY and KEY not in str(calls[0].url) and calls[0].url.params["affiliate_ids"] == "19,22,23" and len(calls[0].url.params["market_ids"].split(",")) <= 12
    assert len(p.events) == 1 and p.events[0].home == "Boston Celtics" and (p.usage.limit, p.usage.days) == (25000000, 10) and p.cost == 6 * len(calls)
    x = by(p)
    assert set(x) == {("19", "Jayson Tatum", "pts"), ("23", "Jayson Tatum", "pts")} and x["19", "Jayson Tatum", "pts"].line == 27.5 and x["19", "Jayson Tatum", "pts"].available and not x["23", "Jayson Tatum", "pts"].available


@pytest.mark.parametrize("pid", ["propline", "parlayapi", "therundown", "kalshi"])
def test_refusals_are_plain_and_hold_no_key(wire, pid, monkeypatch):
    import app.odds.providers.base as base
    clock = [0.0]  # waits pass at once
    monkeypatch.setattr(base, "time", N(sleep=lambda s: clock.__setitem__(0, clock[0] + max(0, s)), monotonic=lambda: clock[0]))
    monkeypatch.setattr(PROVIDERS[pid], "_next", 0.0)
    for code, word in ((401, "rejected"), (403, "plan"), (429, "limit")):
        wire(pid, lambda r: httpx.Response(code, json={"message": KEY}))  # noqa: B023
        with pytest.raises(ProviderError) as e:
            PROVIDERS[pid].check(KEY)
        assert e.value.status == code and word in str(e.value) and KEY not in str(e.value)


# ---------------------------------------------------------------- budgets

def test_daily_plans_are_spent_by_the_day():
    u = collect.note_usage(Usage(100, 1000, 1), {})
    assert collect.allowance(u, None) == 900 and collect.allowance(collect.note_usage(Usage(990, 1000, 1), u), None) == 10
    assert collect.allowance(u, 3000) == 0 and collect.allowance(collect.note_usage(Usage(100, 700, 7), {}), None) == 85


# ---------------------------------------------------------------- one prop out of many feeds

@pytest.fixture(scope="module")
def many(client, league):
    """Two feeds that spell a player differently, a pick'em app and an exchange, all on the same game."""
    collect.setup()
    if "testball" not in LEAGUES:
        from test_book_lines import LG
        LEAGUES["testball"] = LG
    with session() as s:
        g = s.get(Game, "testball:next1")
        p = s.query(Player).filter(Player.team_id == g.home_id, Player.active).order_by(Player.id).first()
        from app.models import Team
        home, away, start, name, pid = s.get(Team, g.home_id).name, s.get(Team, g.away_id).name, g.start_time, p.name, p.id
    ev = lambda i: Event(i, "testball", home, away, start)  # noqa: E731
    feeds = {"propline": [Quote("P1", "draftkings", name, "pts", 20.5, -110, -110), Quote("P1", "fanduel", name, "pts", 21.5, -110, -110), Quote("P1", "prizepicks", name, "pts", 19.5, 100, 100), Quote("P1", "underdog", name, "pts", 20.5, 130, -150)],
             "parlayapi": [Quote("X9", "draftkings", name.upper() + " Jr.", "pts", 20.5, -112, -108), Quote("X9", "betmgm", name, "pts", 20.5, 105, -125), Quote("X9", "underdog", name, "pts", 20.5, 300, 300)],
             "kalshi": [Quote("testball:K", "kalshi", name, "pts", 24.5, 120, -140, ladder=[(19.5, -130, 115), (24.5, 120, -140)])]}
    for f, qs in feeds.items():
        collect.store(f, "testball", Pull([ev(qs[0].event_id)], qs, 1, asked={"pts"}))
    value._cache.clear()
    yield N(pid=pid, feeds=feeds, ev=ev, name=name)
    with session() as s:
        s.query(OddsCurrent).filter(OddsCurrent.provider.in_(("propline", "parlayapi", "kalshi"))).delete()
    value._cache.clear()


def test_feeds_merge_into_one_prop(client, many):
    rows = client.get(f"/api/odds/players/{many.pid}").json()["rows"]
    assert len(rows) == 1  # not one per feed, sportsbook or spelling
    x = rows[0]
    q = {z["book"]: z for z in x["quotes"]}
    assert set(q) == {"draftkings", "fanduel", "betmgm", "prizepicks", "underdog", "kalshi"} and len(x["quotes"]) == 6
    assert q["prizepicks"]["over"] is None and q["prizepicks"]["line"] == 19.5  # the +100 in the feed is a placeholder
    c = x["compare"]
    assert c["common"] == 20.5 and (c["low"], c["high"]) == (19.5, 21.5)  # the exchange's 24.5 threshold is not a disagreement
    assert c["line_over"]["line"] == 19.5 and c["line_over"]["books"][0]["book"] == "prizepicks" and c["line_under"]["books"][0]["book"] == "fanduel"
    assert c["best_over"] is None or c["best_over"]["book"] not in ("prizepicks", "underdog")
    assert x["ladders"][0]["book"] == "kalshi" and len(x["ladders"][0]["lines"]) == 2 and len(x["history"]) > 5
    assert q["prizepicks"]["mark"] == "PP" and q["kalshi"]["provider_name"] == "Kalshi" and q["betmgm"]["under_implied"] == pytest.approx(125 / 225, abs=1e-4)
    assert set(x["records"]) == {"19.5", "20.5", "21.5", "24.5"} and x["records"]["20.5"] == x["analysis"] and x["records"]["24.5"]["l10"]["over"] <= x["analysis"]["l10"]["over"]
    a = x["analysis"]
    assert a["line"] == 20.5 and a["l10"]["n"] == 10 == a["l10"]["over"] + a["l10"]["under"] + a["l10"]["push"]
    last = [g["value"] for g in x["history"]][-10:]
    assert a["l10"]["over"] == sum(v > 20.5 for v in last) and a["l10"]["avg"] == pytest.approx(sum(last) / 10)


def test_tracking_page(client, many):
    get = lambda q: client.get("/api/odds/tracking?league=testball&" + q)  # noqa: E731
    d = get("").json()
    assert d["total"] >= 1 and d["counts"]["compared"] >= 1 and {"draftkings", "prizepicks"} <= {b for b, _ in d["facets"]["books"]}
    json.dumps(d, allow_nan=False)
    for s in ("start", "player", "books", "updated", "moved", "line", "gap", "edge", "l5", "l10", "l20", "season", "opponent"):
        for side in ("", "over", "under"):
            r = get(f"sort={s}&side={side}")
            assert r.status_code == 200 and r.json()["total"] == d["total"], (s, side)
    mine = lambda q: [x for x in get(q).json()["rows"] if x["player"]["id"] == many.pid]  # noqa: E731
    assert [q["book"] for q in mine("books=fanduel")[0]["quotes"]] == ["fanduel"] and not mine("books=caesars") and not mine("player=zzzz") and mine("market=pts") and not mine("market=dunks")
    rates = [max(x["analysis"]["l10"]["over"], x["analysis"]["l10"]["under"]) for x in get("sort=l10").json()["rows"] if x["analysis"] and x["analysis"]["l10"]]
    assert rates == sorted(rates, reverse=True) and all(r * 10 >= 70 for r in [max(x["analysis"]["l10"]["over"], x["analysis"]["l10"]["under"]) for x in get("min_rate=70").json()["rows"]])
    assert get("sort=nope").status_code == 422 and client.get("/api/odds/players/nobody").status_code == 404


def test_exchange_line_is_followed_steadily(client, many):
    k = many.feeds["kalshi"][0]
    cur = lambda: _one("kalshi", many.pid)  # noqa: E731
    go = lambda ln, o, u, lad: collect.store("kalshi", "testball", Pull([many.ev("testball:K")], [Quote(k.event_id, "kalshi", many.name, "pts", ln, o, u, ladder=lad)], 1, asked={"pts"}), utcnow() + timedelta(minutes=1))  # noqa: E731
    go(19.5, -112, -102, [(19.5, -112, -102), (24.5, 118, -138)])
    assert (cur().line, cur().over, cur().line_moves, cur().price_moves) == (24.5, 118, 0, 1)  # both near even: still the same line
    go(19.5, -105, -110, [(19.5, -105, -110), (24.5, 300, -400)])
    assert (cur().line, cur().line_moves) == (19.5, 1)
    with session() as s:
        assert s.get(OddsLadder, cur().key).lines[1] == [24.5, 300, -400]


def test_movement_is_the_middle_of_the_sportsbooks(client, many):
    q = [Quote("P1", b, many.name, "pts", ln, o, u) for b, ln, o, u in (("draftkings", 22.5, -110, -110), ("fanduel", 22.5, -120, 100))]
    collect.store("propline", "testball", Pull([many.ev("P1")], q, 1, asked={"dunks"}), utcnow() + timedelta(minutes=2))
    value._cache.clear()
    x = client.get(f"/api/odds/players/{many.pid}").json()["rows"][0]
    m = x["movement"]
    assert len(m["steps"]) >= 2 and m["to"]["line"] == 22.5 and m["from"]["line"] in (20.5, 21.0) and m["steps"] == sorted(m["steps"], key=lambda z: z["at"])


def test_a_sportsbook_joining_is_not_movement(client, many):
    before = client.get(f"/api/odds/players/{many.pid}").json()["rows"][0]["movement"]["steps"]
    collect.store("parlayapi", "testball", Pull([many.ev("X9")], [Quote("X9", b, many.name, "pts", before[-1]["line"], -110, -110) for b in ("caesars", "betrivers")], 1, asked={"dunks"}), utcnow() + timedelta(minutes=3))
    value._cache.clear()
    after = client.get(f"/api/odds/players/{many.pid}").json()["rows"][0]["movement"]["steps"]
    assert len(after) <= len(before) and after[-1]["line"] == before[-1]["line"] and after[-1]["books"] == before[-1]["books"] + 2


def test_an_exchange_alone_is_never_an_opportunity():
    x = {"injury": None, "estimate": {"validation": {"ok": True}}, "quotes": [{"kind": "exchange", "state": "live"}], "_lean": 0}
    b = {"_ev": .1, "_evc": .05, "gap": .08, "side": "under"}
    assert value.hold(x, b) == "exchange_only"
    x["quotes"].append({"kind": "sportsbook", "state": "live"})
    assert value.hold(x, b) is None
    assert value.hold({**x, "_lean": -0.05}, b) == "leaning" and value.hold({**x, "_lean": -0.05}, {**b, "side": "over"}) is None


def test_health_is_recorded(client, wire):
    wire("kalshi", lambda r: httpx.Response(429, headers={"x-ratelimit-reset": "600"}, json={}))
    with session() as s:
        from app.models import OddsProvider
        s.get(OddsProvider, "kalshi").config = {"leagues": ["epl"]}
    assert "no player lines" in collect.run("kalshi")["epl"]["note"]
    p = next(z for z in client.get("/api/admin/odds", headers=ADMIN).json()["providers"] if z["id"] == "kalshi")
    assert p["key"] == "none needed" and p["keyless"] and set(p["last_day"]) == {"pulls", "failed", "changes", "cost", "seconds"}
    assert client.patch("/api/admin/odds/providers/kalshi", json={"key": KEY}, headers=ADMIN).status_code == 422


def test_asking_for_more_sportsbooks_is_the_admins_choice(client):
    with session() as s:
        assert len(collect.book_names(s, "the_odds_api", {"book_limit": 10})) == 10 and collect.book_names(s, "the_odds_api", {"book_limit": 10})[:4] == ["draftkings", "fanduel", "betmgm", "williamhill_us"]
        assert len(collect.book_names(s, "propline", {"book_limit": 10})) == sum(1 for b in s.query(Sportsbook).filter(Sportsbook.enabled, Sportsbook.known) if "propline" in BOOKS[b.id].ids)


def _one(provider, pid):
    with session() as s:
        return s.query(OddsCurrent).filter_by(provider=provider, player_id=pid).one()


def test_first_names_that_look_like_suffixes():
    assert person("V. Hedman") == "v hedman" and person("Kenneth Walker III") == "kenneth walker"


def test_streaks():
    x = {"opponent": None}
    h = [{"value": v, "season": 1, "home": True, "opp_id": "a"} for v in (1, 9, 9, 9)]
    assert analysis.against(x, h, 5)["streak"] == 3 and analysis.against(x, h[:1], 5)["streak"] == -1 and analysis.against(x, [], 5)["season"] is None


def test_names_with_a_team_tag_and_short_forms_reach_one_player():
    from app.odds.match import Matcher, person
    assert person("Devin Booker (PHX)") == person("Devin Booker") and person("J.J. McCarthy (NYG)") == person("JJ McCarthy")
    m = Matcher.__new__(Matcher)
    m.rosters = {"h": [(person(n), N(name=n)) for n in ("Chig Okonkwo", "Jacory Croskey-Merritt", "Josh Allen")], "a": [(person(n), N(name=n)) for n in ("KC Concepcion", "Jordan Allen")]}
    g = N(home_id="h", away_id="a")
    for given, ours in (("Chigoziem Okonkwo", "Chig Okonkwo"), ("Jacory Merritt", "Jacory Croskey-Merritt"), ("Kevin Concepcion", "KC Concepcion"), ("Josh Allen (BUF)", "Josh Allen")):
        assert m.player(g, given).name == ours
    assert m.player(g, "Marcus Allen") is None


def test_the_market_gets_more_say_when_more_sportsbooks_agree():
    q = dict(book="a", book_name="A", key="k", provider="p", line=9.5, over=-110, under=-110, seen_at=None, p_over=.60, p_under=.40, p_push=0.0, market_over=.50)
    x = {"estimate": {"validation": {"ok": True}}, "_lean": 0.0}
    assert [value._side(x, {**q, "market_books": n}, "over")["cautious"] for n in (1, 2, 4, 14)] == pytest.approx([.55, .55, .525, .52])
    assert value._side({**x, "_lean": .10}, {**q, "market_books": 2}, "over")["cautious"] == pytest.approx(.50)
