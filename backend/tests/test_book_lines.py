"""Sportsbook lines, against a stand-in for the feeds. Every price here is invented for the test and exists nowhere else."""
import json
import re
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select, text

from app.core import engine as eng
from app.db import engine as db, session, utcnow
from app.models import Game, Injury, OddsCurrent, OddsProvider, OddsQuote, Player, Projection, PropRecord
from app.odds import collect, markets, maths, value, vault
from app.odds.markets import OddsLeague, PropMarket
from app.odds.match import Matcher, person
from app.odds.providers import PROVIDERS
from app.odds.providers.base import Usage
from conftest import ADMIN

KEY = "secret-key-that-must-never-leak"
LG = OddsLeague("testball", "Test League", "Testball", "testball", "TEST", 2, (PropMarket("pts", "Points", "points", "player_points", "points"), PropMarket("dunks", "Dunks", "dunks", "player_dunks", "dunks", ("dunks",))))
iso = lambda t: t.isoformat() + "Z"  # noqa: E731


class Feed:
    """Answers like both providers. `lines` = {(player name, book, market): (line, over, under)}"""
    def __init__(self):
        with session() as s:
            g = s.get(Game, "testball:next0")
            self.start, self.home, self.away = g.start_time, "T0", "T1"
        self.lines, self.calls, self.used, self.limit, self.fail, self.reject = {}, [], 10, 500, None, None

    def __call__(self, r: httpx.Request):
        self.calls.append(r)
        if self.fail:
            return httpx.Response(self.fail, json={"message": "no"})
        if "the-odds-api" in r.url.host:
            assert r.url.params["apiKey"] == KEY
            h = lambda: {"x-requests-remaining": str(self.limit - self.used), "x-requests-used": str(self.used)}  # noqa: E731
            if r.url.path.endswith("/events"):
                return httpx.Response(200, json=[{"id": "E1", "commence_time": iso(self.start), "home_team": self.home, "away_team": self.away}, {"id": "E9", "commence_time": iso(utcnow() - timedelta(hours=1)), "home_team": "T2", "away_team": "T3"}], headers=h())
            if r.url.path.endswith("/odds"):
                if self.reject and self.reject in r.url.params["markets"].split(","):
                    return httpx.Response(422, json={"message": f"Invalid markets: {self.reject}"})
                self.used += len(r.url.params["markets"].split(","))
                bk = {}
                for (who, b, m), (ln, o, u) in self.lines.items():
                    out = bk.setdefault(b, {}).setdefault(m, [])
                    out += [{"name": n, "description": who, "price": p, "point": ln} for n, p in (("Over", o), ("Under", u)) if p]
                return httpx.Response(200, headers=h(), json={"id": "E1", "commence_time": iso(self.start), "home_team": self.home, "away_team": self.away, "bookmakers": [
                    {"key": b, "title": b, "markets": [{"key": "player_" + ("points" if m == "pts" else m), "last_update": iso(utcnow()), "outcomes": o} for m, o in ms.items()]} for b, ms in bk.items()]})
            return httpx.Response(200, json=[], headers=h())
        assert r.headers["x-api-key"] == KEY and KEY not in str(r.url)
        if r.url.path.endswith("/usage"):
            return httpx.Response(200, json={"data": {"email": "someone@example.com", "rateLimits": {"per-month": {"current-entities": self.used, "max-entities": self.limit}}}})
        odds, players = {}, {}
        for (who, b, m), (ln, o, u) in self.lines.items():
            pid = who.upper().replace(" ", "_")
            players[pid] = {"name": who}
            stat = "points" if m == "pts" else m
            for side, p in (("over", o), ("under", u)):
                if p:
                    odds.setdefault(f"{stat}-{pid}-game-ou-{side}", {"statID": stat, "statEntityID": pid, "playerID": pid, "periodID": "game", "betTypeID": "ou", "sideID": side, "marketName": f"{who} {stat.title()} Over/Under", "byBookmaker": {}})[
                        "byBookmaker"][b] = {"odds": f"{p:+d}", "overUnder": str(ln), "available": True, "lastUpdatedAt": iso(utcnow()), "openOdds": "-110", "openOverUnder": str(ln - 1)}
        self.used += 1
        return httpx.Response(200, json={"data": [{"eventID": "S1", "leagueID": "TEST", "status": {"startsAt": iso(self.start), "started": False}, "teams": {"home": {"names": {"long": self.home}}, "away": {"names": {"long": self.away}}}, "players": players, "odds": odds}]})


@pytest.fixture(scope="module")
def feed(client, league):
    markets.register(LG)
    f = Feed()
    for p in PROVIDERS.values():
        p.transport, p.per_second = httpx.MockTransport(f), 1e6
    yield f
    for p in PROVIDERS.values():
        p.transport = None


@pytest.fixture(scope="module")
def ready(client, feed):
    for pid in ("sportsgameodds", "the_odds_api"):
        r = client.patch(f"/api/admin/odds/providers/{pid}", headers=ADMIN, json={"key": KEY, "leagues": ["testball"]})
        assert r.status_code == 200 and KEY not in r.text
    return feed


def star(n=0):
    """A player in the T0-T1 game with a projection, and our own chance of the over at a line near it."""
    with session() as s:
        rows = s.execute(select(Projection, Player.name).join(Player, Player.id == Projection.player_id).where(Projection.game_id == "testball:next0", Projection.market == "pts").order_by(Projection.mean.desc())).all()
    pj, name = rows[n]
    line = round(pj.mean) + 0.5
    o, _, _ = value.probabilities(eng.artifact("testball")["models"]["pts"], [pj.mean], [line])
    return name, line, float(o[0]), pj


def price(p):
    return maths.american(1 / p)


def run(pid="the_odds_api"):
    value._cache.clear()
    r = collect.run(pid, manual=True)
    value._cache.clear()
    return r.get("testball")


# ---------------------------------------------------------------- arithmetic

def test_odds_arithmetic():
    assert maths.decimal(150) == 2.5 and maths.decimal(-200) == 1.5 and maths.decimal(100) == 2
    assert [maths.american(maths.decimal(x)) for x in (150, -200, -110, 100, 2500)] == [150, -200, -110, 100, 2500]
    p, m = maths.fair(-110, -110)
    assert p == 0.5 and m == pytest.approx(0.04762, abs=1e-4)
    assert maths.fair(-110, None) is None and maths.fair(150, 150) is None  # one-sided, and impossible
    assert maths.fair(-150, 120)[0] == pytest.approx(0.6 / (0.6 + 1 / 2.2))
    assert maths.ev(0.5, 0, 100) == 0 and maths.ev(0.45, 0.1, 100) == pytest.approx(0)  # a push returns the stake
    assert [maths.valid(x) for x in ("+105", "-110", 50, None, "x", "0")] == [105, -110, None, None, None, None]


def test_probabilities_are_consistent(league):
    f = eng.artifact("testball")["models"]["pts"]
    lines = [x / 2 for x in range(1, 80)]
    o, u, p = value.probabilities(f, [18.0] * len(lines), lines)
    assert (o + u + p == pytest.approx(1)) and all(p[i] == pytest.approx(0, abs=1e-9) for i, x in enumerate(lines) if x % 1)
    half = [o[i] for i, x in enumerate(lines) if x % 1]
    assert all(a >= b - 1e-9 for a, b in zip(half, half[1:]))  # a higher line is never easier to beat
    assert p[lines.index(18.0)] > 0.02  # a whole-number line can land exactly


def test_names():
    assert person("P.J. Washington") == person("P. J. Washington Jr.") == "pj washington"
    assert person("Nikola Jokić") == "nikola jokic" and person("De'Aaron Fox") == "deaaron fox"


def test_market_names_need_proof():
    assert markets.resolve("nhl", "sgo", "goals", "Player Goals Over/Under").key == "goals"
    assert markets.resolve("nhl", "sgo", "points", "Player Goals") is None  # not a name we have confirmed for hockey
    assert markets.resolve("nba", "sgo", "rebounds", "Player Something") is None
    for lg in markets.LEAGUES.values():
        for a in ("toa", "sgo"):
            ids = [getattr(m, a) for m in lg.markets if getattr(m, a)]
            assert len(ids) == len(set(ids)), (lg.id, a)


def test_matching_refuses_to_guess(client, league):
    with session() as s:
        m = Matcher(s, "testball")
        g = m.game("T0", "T1", s.get(Game, "testball:next0").start_time)
        assert g.id == "testball:next0"
        assert m.game("T0", "T2", g.start_time) is None and m.game("T0", "Nobody", g.start_time) is None
        assert m.game("T0", "T1", g.start_time + timedelta(days=3)) is None
        assert m.player(g, "Player T1 3").id == "testball:T1p3" and m.player(g, "Player T5 3") is None and m.player(g, "P") is None


# ---------------------------------------------------------------- before and after connecting

def test_nothing_is_shown_without_a_feed(client, league):
    collect.setup()
    s = client.get("/api/odds/status").json()
    assert not s["sportsbooks"] and [p["id"] for p in s["providers"] if p["connected"]] == ["kalshi"] and {b["id"] for b in s["books"]} >= {"draftkings", "fanduel", "betmgm", "caesars", "espnbet", "fanatics", "betrivers"}
    for u in ("board", "opportunities", "moves", "results"):
        assert client.get("/api/odds/" + u).json()["total"] == 0


def test_keys_go_in_and_never_come_out(client, feed):
    u = "/api/admin/odds/providers/the_odds_api"
    assert client.patch(u, json={"key": KEY}).status_code == 401 and client.get("/api/admin/odds").status_code == 401
    assert client.patch(u, json={"key": "a b"}, headers=ADMIN).status_code == 422
    assert client.patch(u, json={"key": KEY, "leagues": ["testball"]}, headers=ADMIN).status_code == 200
    with session() as s:
        row = s.get(OddsProvider, "the_odds_api")
        assert KEY not in row.secret and vault.key("the_odds_api", row) == KEY
    assert client.post(u + "/test", headers=ADMIN).status_code == 200
    feed.fail = 401
    r = client.post(u + "/test", headers=ADMIN)
    feed.fail = None
    assert r.status_code == 502 and "rejected" in r.json()["detail"]
    for a in ("/api/admin/odds", "/api/odds/status"):
        assert KEY not in client.get(a, headers=ADMIN).text
    d = client.delete(u + "/key", headers=ADMIN).json()
    assert next(p for p in d["providers"] if p["id"] == "the_odds_api")["key"] is None


# ---------------------------------------------------------------- collecting

def test_collect_compare_and_find_value(client, ready):
    name, line, p, _ = star()
    b, bl, bp, pj = star(3)
    up = float(value.probabilities(eng.artifact("testball")["models"]["pts"], [pj.mean], [bl + 1])[0][0])  # one point higher, priced to match
    # Two books price the star fairly at our own estimate minus nine points; a third pays more. The other player is priced at our estimate.
    q = p - 0.09
    fairly = lambda z: (price(min(.95, z * 1.04)), price(min(.95, (1 - z) * 1.04)))  # noqa: E731
    ready.lines = {(name, "draftkings", "pts"): (line, *fairly(q)), (name, "fanduel", "pts"): (line, *fairly(q)), (name, "betmgm", "pts"): (line, price(q * 1.005), price(min(.95, (1 - q) * 1.05))),
                   (b, "draftkings", "pts"): (bl, *fairly(bp)), (b, "fanduel", "pts"): (bl + 1, *fairly(up)), ("Player T7 1", "draftkings", "pts"): (9.5, -110, -110), (b, "newbook", "pts"): (bl, 300, -400)}
    r = run()
    assert r["games"] == 1 and r["lines"] == 6 and r["players_unmatched"] == ["Player T7 1"], r
    d = client.get("/api/odds/board?league=testball").json()
    assert d["total"] == 3 and "newbook" not in json.dumps([x["quotes"] for x in d["rows"]])  # unknown sportsbooks wait for an admin
    x = next(z for z in d["rows"] if z["player"]["name"] == name)
    assert x["compare"]["books"] == 3 and x["compare"]["best_over"]["book"] == "betmgm" and x["compare"]["common"] == line
    y = next(z for z in d["rows"] if z["player"]["name"] == b)
    assert y["compare"]["line_gap"] == 1 and y["compare"]["meaningful"] and not y["value"]["qualifies"]
    un = next(z for z in d["rows"] if z["player"]["name"] == "Player T7 1")
    assert un["estimate"] is None and un["value"] is None and un["compare"]["best_over"] is None and "matched" in un["no_estimate"]
    o = client.get("/api/odds/opportunities?league=testball").json()
    assert o["total"] == 1 and o["examined"] == 3 and sum(h["n"] for h in o["held"]) == 2
    v = o["rows"][0]["value"]
    assert (v["book"], v["side"], v["line"]) == ("betmgm", "over", line) and v["ev"] > v["ev_cautious"] > 0
    assert v["p_model"] == pytest.approx(p, abs=1e-3) and v["p_market"] == pytest.approx(q, abs=0.01) and v["score"] == pytest.approx(sum(k["score"] for k in v["parts"]), abs=0.6)
    json.dumps(o, allow_nan=False)
    w = client.get(f"/api/odds/props/{x['id']}").json()
    assert [s["id"] for s in w["sections"]] == ["why", "season", "recent", "opponent", "injuries", "role", "books", "price", "against", "fail"]
    assert all(s["text"] or s["bullets"] for s in w["sections"]) and len(w["history"]) == 20 and "BetMGM" in w["sections"][0]["text"][0]
    u = client.get(f"/api/odds/props/{x['id']}?side=under&book=fanduel").json()
    assert u["chosen"]["side"] == "under" and not u["chosen"]["qualifies"] and u["sections"][0]["title"] == "How it compares"
    assert client.get(f"/api/odds/props/{un['id']}").json()["sections"] == []
    assert client.get("/api/odds/props/none").status_code == 404


@pytest.mark.parametrize("q,n", [("player=t0", None), ("team=T1", None), ("market=pts", 3), ("market=dunks", 0), ("books=betmgm", 1), ("books=fanduel,betmgm", 2), ("sport=Testball", 3), ("sport=Hockey", 0), ("min_odds=5000", 0), ("only=differences", None), ("game=testball:next0", 3), ("date=2001-01-01", 0)])
def test_filters(client, ready, q, n):
    for u in ("board", "opportunities", "moves"):
        r = client.get(f"/api/odds/{u}?{q if u == 'board' else q.replace('only=differences', '')}")
        assert r.status_code == 200, r.text
        if u == "board" and n is not None:
            assert r.json()["total"] == n


def test_one_book_is_never_a_best_price(client, ready):
    x = client.get("/api/odds/board?league=testball&books=betmgm").json()["rows"][0]
    assert x["compare"]["best_over"] is None and x["compare"]["books"] == 1
    assert x["quotes"][0]["market_books"] == 3  # the fair chance still comes from every confirmed sportsbook


def test_record_is_frozen(client, ready):
    a = value.record()
    assert a["tracked"] == 2 and a["pick"] == 1 and a["log"] == 2 and value.record() == {"tracked": 0, "pick": 0, "log": 0}
    r = client.get("/api/odds/results?stage=pick").json()
    assert r["total"] == 1 and r["rows"][0]["result"] == "pending" and r["rows"][0]["book_name"] == "BetMGM"
    for t in ("odds_quotes", "projection_log", "prop_records"):
        for sql in (f"delete from {t}", f"update {t} set line = 1"):
            with pytest.raises(Exception, match="immutable"):
                with db.begin() as c:
                    c.execute(text(sql))


def test_line_moves_price_moves_and_removals(client, ready):
    name, line, _, _ = star()
    b, bl, _, _ = star(3)
    old = dict(ready.lines)
    _, o, u = old[name, "draftkings", "pts"]
    ready.lines[name, "draftkings", "pts"] = (line + 1, o, u)
    ready.lines[name, "fanduel", "pts"] = (line, o, 150)
    del ready.lines[b, "fanduel", "pts"]
    r = run()
    assert r["changes"] == 2 and r["removed"] == 1
    m = client.get("/api/odds/moves?league=testball").json()
    k = {(z["book"], z["player"]["name"]): z for z in m["rows"]}
    assert m["line"] == 1 and m["price"] == 1 and k["draftkings", name]["kind"] == "line" and k["fanduel", name]["kind"] == "price"
    z = k["draftkings", name]
    assert z["open"]["line"] == line and z["line"] == line + 1 and z["toward"] == "over" and z["open"]["source"] == "first_seen" and [s["change"] for s in z["steps"]] == ["first", "line"]
    q = next(x for x in client.get(f"/api/odds/board?player={b.replace(' ', '%20')}").json()["rows"])["quotes"]
    assert {i["book"]: i["state"] for i in q}["fanduel"] == "off"
    ready.lines = old
    run()
    with session() as s:
        ch = [c for c, in s.execute(select(OddsQuote.change).where(OddsQuote.provider == "the_odds_api", OddsQuote.player_name == b, OddsQuote.book == "fanduel").order_by(OddsQuote.id))]
    assert ch == ["first", "removed", "returned"]


def test_old_lines_are_stale_not_live(client, ready):
    with session() as s:
        s.execute(text("update odds_current set seen_at = :t"), {"t": utcnow() - timedelta(minutes=45)})
    value._cache.clear()
    d = client.get("/api/odds/board?league=testball").json()
    assert d["live"] == 0 and {q["state"] for x in d["rows"] for q in x["quotes"]} == {"stale"} and all(x["compare"]["best_over"] is None and x["value"] is None for x in d["rows"])
    o = client.get("/api/odds/opportunities?league=testball").json()
    assert o["total"] == 0 and o["held"][0]["id"] == "stale"
    run()
    assert client.get("/api/odds/opportunities?league=testball").json()["total"] == 1


def test_injured_unproven_and_too_good(client, ready, monkeypatch):
    pj = star()[3]
    get = lambda: (value._cache.clear(), client.get("/api/odds/opportunities?league=testball").json())[1]  # noqa: E731
    with session() as s:
        s.add(Injury(player_id=pj.player_id, league_id="testball", team_id=pj.team_id, status="Out", availability="out", injury="Knee", as_of="today"))
    d = get()
    assert d["total"] == 0 and "unavailable" in {h["id"] for h in d["held"]}
    with session() as s:
        s.delete(s.get(Injury, pj.player_id))
    monkeypatch.setattr(value, "MAX_CAL_ERROR", 0)
    d = get()
    assert d["total"] == 0 and "not_validated" in {h["id"] for h in d["held"]}
    x = client.get("/api/odds/board?league=testball").json()["rows"]
    assert all(z["value"]["ev"] is None for z in x if z["value"])  # no expected value without proof
    monkeypatch.setattr(value, "MAX_CAL_ERROR", 0.2)
    monkeypatch.setattr(value, "MAX_GAP", 0.05)
    assert "too_large" in {h["id"] for h in get()["held"]}


def test_second_feed_and_provider_openers(client, ready):
    n = client.get("/api/odds/board?league=testball").json()["total"]
    r = run("sportsgameodds")
    assert r["lines"] == 6 and not r["unknown"], r
    d = client.get("/api/odds/board?league=testball").json()
    assert d["total"] == n + (1 if n == 2 else 0) or d["total"] == n  # the same props, not a second copy
    name = star()[0]
    x = next(z for z in d["rows"] if z["player"]["name"] == name)
    assert len(x["quotes"]) == 3 and len({q["book"] for q in x["quotes"]}) == 3
    with session() as s:
        c = s.scalars(select(OddsCurrent).where(OddsCurrent.provider == "sportsgameodds", OddsCurrent.player_name == name)).first()
        assert c.open_source == "provider" and c.open_line == c.line - 1 and c.open_over == -110
        assert "someone@example.com" not in json.dumps(s.get(OddsProvider, "sportsgameodds").usage)


def test_a_rejected_market_does_not_lose_the_rest(client, ready):
    ready.reject = "player_dunks"
    r = run()
    ready.reject = None
    assert r["lines"] == 6 and r["unknown"]["player_dunks"] == 1 and "error" not in r


def test_failures_are_reported_without_the_key(client, ready):
    before = client.get("/api/odds/board?league=testball").json()["total"]
    for code, word in ((500, "HTTP 500"), (429, "limit"), (403, "plan")):
        ready.fail = code
        PROVIDERS["the_odds_api"].transport = httpx.MockTransport(ready)
        import app.odds.providers.base as base
        sleep, base.time.sleep = base.time.sleep, lambda _: None
        run()
        base.time.sleep = sleep
        a = client.get("/api/admin/odds", headers=ADMIN)
        p = next(z for z in a.json()["providers"] if z["id"] == "the_odds_api")
        assert p["status"] == "error" and word in p["error"] and KEY not in a.text and p["next_due"] > iso(utcnow())
    ready.fail = None
    assert client.get("/api/odds/board?league=testball").json()["total"] == before  # a failed pull removes nothing
    run()
    assert client.get("/api/admin/odds", headers=ADMIN).json()["providers"][list(PROVIDERS).index("the_odds_api")]["status"] == "ok"


def test_budget():
    now = utcnow()
    u = collect.note_usage(Usage(100, 500), {})
    left = collect.allowance(u, None)
    assert 0 < left <= 400 and collect.allowance(u, None, manual=True) == 400 and collect.allowance(u, 100) == 0 and collect.allowance({}, None) is None
    v = collect.note_usage(Usage(100 + left, 500), u)
    assert collect.allowance(v, None) == 0
    assert collect.next_time(5, 0, 10).date() > now.date() and collect.next_time(5, None, 10) <= now + timedelta(minutes=11)
    assert collect.next_time(5, 10, 10) > collect.next_time(5, 5000, 10)
    assert collect.note_usage(Usage(3, 500), v)["day_start_used"] == 3  # the plan's month rolled over


def test_nothing_is_spent_when_the_day_is_used_up(client, ready):
    with session() as s:
        r = s.get(OddsProvider, "the_odds_api")
        r.config = {**collect.config(r), "monthly_cap": 0}
    n = len(ready.calls)
    out = run()
    assert "Skipped" in out["note"] and not [c for c in ready.calls[n:] if c.url.path.endswith("/odds")]
    with session() as s:
        r = s.get(OddsProvider, "the_odds_api")
        r.config = {**collect.config(r), "monthly_cap": None}


def test_admin_controls(client, ready):
    assert client.patch("/api/admin/odds/books/fanduel", json={"enabled": False}).status_code == 401
    b = client.patch("/api/admin/odds/books/fanduel", json={"enabled": False}, headers=ADMIN).json()
    assert not next(z for z in b if z["id"] == "fanduel")["enabled"]
    value._cache.clear()
    assert "fanduel" not in client.get("/api/odds/board?league=testball").text.replace("facets", "")
    client.patch("/api/admin/odds/books/fanduel", json={"enabled": True}, headers=ADMIN)
    assert any(z["id"] == "newbook" and not z["known"] and not z["enabled"] for z in b)
    u = "/api/admin/odds/providers/"
    assert client.patch(u + "the_odds_api", json={"leagues": ["atp"]}, headers=ADMIN).status_code == 422
    assert client.patch(u + "nope", json={"enabled": True}, headers=ADMIN).status_code == 404
    client.patch(u + "the_odds_api", json={"enabled": False}, headers=ADMIN)
    assert client.post(u + "the_odds_api/refresh", headers=ADMIN).status_code == 409
    client.patch(u + "the_odds_api", json={"enabled": True}, headers=ADMIN)


def test_nothing_to_the_browser_contains_a_key():
    """The interface has no place that could hold a provider key: it only sends one."""
    from app.config import ROOT
    src = "".join(f.read_text() for f in (ROOT / "frontend" / "src").rglob("*.ts*"))
    assert not re.search(r"(api\.(sportsgameodds|the-odds-api|prop-line)|external-api-read\.kalshi|parlay-api\.com/v1|therundown\.io/api)", src)


def test_leave_a_closing_line(client, ready):
    """Last confirmation before the start, for the settlement test that follows in test_flow and test_odds_close."""
    run()
    value.record()
    with session() as s:
        assert s.scalar(select(func.count()).select_from(PropRecord)) >= 3
