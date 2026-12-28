import copy
import json

import pytest
from sqlalchemy import select, text, update
from datetime import timedelta

from app.core import engine
from app.db import engine as db, session, utcnow
from app.models import Outcome, Prediction, PredictionEvent
from conftest import ADMIN, CONFIG


def rows(client, **k):
    q = "&".join(f"{a}={b}" for a, b in {"league": "testball", "kind": "all", "limit": 300, **k}.items())
    return client.get(f"/api/predictions?{q}").json()


def test_model_beats_the_season_average_and_finds_the_weak_defence(client, league):
    m = client.get("/api/models/testball").json()["markets"][0]
    assert m["mae"] < m["mae_season_avg"]
    ps = [client.get(f"/api/players/testball:T1p{i}").json()["projections"] for i in range(7)]  # T1 plays T0 next
    opp = [s["delta"] for p in ps if "pts" in p for s in p["pts"]["drivers"]["steps"] if s["key"] == "opp"]
    assert opp and min(opp) > 0  # everyone facing T0 is moved up


def test_prediction_payload(client, league):
    d = rows(client)
    assert d["total"] > 0
    for p in d["rows"]:
        assert 0.5 < p["probability"] < 1 and 0 <= p["confidence"] <= 100 and p["status"] == "pending"
    x = client.get(f"/api/predictions/{d['rows'][0]['id']}").json()
    assert len(x["explanation"]["sections"]) >= 7
    e = x["evidence"]
    assert abs(e["drivers"]["start"] + sum(s["delta"] for s in e["drivers"]["steps"]) - x["projection"]) < 0.02  # steps add up
    json.dumps(x, allow_nan=False)


def test_every_public_page(client, league):
    pid = rows(client)["rows"][0]["player"]["id"]
    for u in ("leagues", "dashboard?league=testball", "games?league=testball", "games/testball:next0", "players?league=testball&q=t0", f"players/{pid}", "teams?league=testball", "teams/testball:tT0",
              "injuries?league=testball", "history", "history/summary", "models/testball", "sources", "health", "saved", f"probability?game_id=testball:next0&player_id={pid}&market=pts&line=9.5"):
        r = client.get("/api/" + u, headers={"X-Client-Id": "test-client-0001"})
        assert r.status_code in ((200, 404) if u.startswith("prob") else (200,)), (u, r.text)
        json.dumps(r.json(), allow_nan=False)
    for u in ("players/testball:nobody", "games/x", "predictions/99999999", "dashboard?league=none", "teams/none"):
        assert client.get("/api/" + u).status_code == 404, u
    assert client.get("/api/predictions?sort=evil").status_code == 422


def test_player_who_missed_games(client, league):
    """A blank note next to a filled one must reach the browser as null, not NaN."""
    from app.db import upsert
    from app.models import PlayerGame
    pid = "testball:T2p6"
    with session() as s:
        g = s.scalars(select(PlayerGame).where(PlayerGame.player_id == pid).order_by(PlayerGame.game_date)).first()
        row = {c.name: getattr(g, c.name) for c in g.__table__.columns} | {"played": False, "stats": {}}
        upsert(s, PlayerGame, [row | {"game_id": "testball:m1", "note": None, "started": None}, row | {"game_id": "testball:m2", "note": "COACH'S DECISION", "started": False}])
    r = client.get("/api/players/" + pid)
    assert r.status_code == 200 and {m["note"] for m in r.json()["missed"]} == {None, "COACH'S DECISION"}


def test_save_and_unsave(client, league):
    pid, me, you = rows(client)["rows"][0]["id"], {"X-Client-Id": "client-aaaaaaaaaaaa"}, {"X-Client-Id": "client-bbbbbbbbbbbb"}
    assert client.put(f"/api/saved/{pid}", headers=me).status_code < 300
    assert [p["id"] for p in client.get("/api/saved", headers=me).json()] == [pid]
    assert client.get("/api/saved", headers=you).json() == []
    client.delete(f"/api/saved/{pid}", headers=me)
    assert client.get("/api/saved", headers=me).json() == []


def test_admin_needs_the_token(client):
    for h in ({}, {"X-Admin-Token": "nope"}):
        assert client.get("/api/admin/check", headers=h).status_code == 401
        assert client.post("/api/admin/leagues", json=CONFIG, headers=h).status_code == 401
        assert client.post("/api/admin/probe", json={"url": "https://example.com/a.csv", "season": 2026}, headers=h).status_code == 401
    assert client.get("/api/admin/check", headers=ADMIN).status_code == 204
    assert client.post("/api/admin/probe", json={"url": "https://169.254.169.254/x", "season": 2026}, headers=ADMIN).status_code == 400


def test_incomplete_league_shows_nothing_and_leaves_others_alone(client, league):
    before = rows(client)
    r = client.get("/api/admin/templates", headers=ADMIN).json()
    assert len(r) >= 15
    t = next(x for x in r if x["id"] == "epl")
    assert client.post("/api/admin/leagues", json=t["config"], headers=ADMIN).status_code == 201
    l = next(x for x in client.get("/api/leagues").json()["leagues"] if x["id"] == "epl")
    assert l["status"] == "incomplete" and l["rows"] == 0 and l["problems"]
    assert client.get("/api/dashboard?league=epl").json()["top"] == []
    assert rows(client) == before
    assert client.post("/api/admin/leagues", json=t["config"], headers=ADMIN).status_code == 409
    assert client.patch("/api/admin/leagues/epl", json={"enabled": False}, headers=ADMIN).status_code == 200
    assert client.delete("/api/admin/leagues/epl", headers=ADMIN).status_code == 204
    assert client.delete("/api/admin/leagues/nba", headers=ADMIN).status_code == 404
    assert client.delete("/api/admin/leagues/testball", headers=ADMIN).status_code == 409  # has history


def test_every_template_is_valid(client):
    from app.sports.declarative import DeclarativeModule
    for t in client.get("/api/admin/templates", headers=ADMIN).json():
        DeclarativeModule.from_config(t["config"])


@pytest.mark.parametrize("change,word", [(dict(exposure="nope"), "Playing-time"), (dict(id="Bad Id"), "lower-case"), (dict(advanced=[dict(key="x", label="X", short="X", formula="pts/ghost")]), "ghost"),
                                         (dict(markets=[dict(key="ghost", label="G", unit="g", min_average=1, milestones=[1])]), "ghost")])
def test_bad_definitions_are_explained(client, change, word):
    r = client.post("/api/admin/leagues", json={**copy.deepcopy(CONFIG), "id": "other", **change}, headers=ADMIN)
    assert r.status_code == 422 and word in json.dumps(r.json(), ensure_ascii=False)


@pytest.mark.parametrize("sql", ["UPDATE predictions SET probability = 0.99", "DELETE FROM predictions"])
def test_predictions_cannot_be_changed(league, sql):
    with pytest.raises(Exception, match="immutable"):
        with db.begin() as c:
            c.execute(text(sql))


def test_rerun_is_stable_then_changes_are_superseded(client, league):
    r = engine.run("testball")
    assert r["new"] == 0 and r["withdrawn"] == 0 and r["unchanged"] > 0
    with session() as s:
        old = s.scalars(engine.select(Prediction).where(Prediction.league_id == "testball")).first()
        row = {c.name: getattr(old, c.name) for c in old.__table__.columns if c.name not in ("id", "created_at")}
        oid, was = old.id, old.probability
    engine.publish("testball", [{**row, "probability": min(0.98, was + 0.1)}], {row["game_id"]})
    with session() as s:
        assert s.get(Prediction, oid).probability == was  # original untouched
        assert s.scalar(select(PredictionEvent.event).where(PredictionEvent.prediction_id == oid)) == "superseded"


def test_source_failure_keeps_data_and_is_reported(client, league):
    n = next(x for x in client.get("/api/leagues").json()["leagues"] if x["id"] == "testball")["rows"]
    league.fail = True
    engine.run("testball")
    league.fail = False
    l = next(x for x in client.get("/api/leagues").json()["leagues"] if x["id"] == "testball")
    assert l["rows"] == n and any("503" in p for p in l["problems"])


def test_empty_roster_keeps_predictions(client, league):
    from app.models import Player
    before = client.get("/api/predictions?league=testball&kind=all").json()["total"]
    with session() as s:
        s.query(Player).filter(Player.league_id == "testball").update({"active": False})
    try:
        with pytest.raises(ValueError, match="No current players"):
            engine.run("testball", sync=False)
        assert before and client.get("/api/predictions?league=testball&kind=all").json()["total"] == before
    finally:
        with session() as s:
            s.query(Player).filter(Player.league_id == "testball").update({"active": True})


def test_settlement(client, league):
    """Finish the games: hits, misses and a void, each graded exactly once."""
    r = engine.run("testball")
    assert r["ok"]
    live = [p for p in rows(client)["rows"]]
    sat = live[0]["player"]["id"].split(":")[1]
    import pandas as pd
    g = league.games
    up = g["state"] == "PRE"
    new = []
    for i in g.index[up]:
        for t in (g.at[i, "home"], g.at[i, "away"]):
            for k in range(7):
                if f"{t}p{k}" != sat:
                    new.append(dict(season=2026, game=g.at[i, "game"], pid=f"{t}p{k}", name=f"Player {t} {k}", team=t, pos="GFC"[k % 3], minutes="30:00", points=11, shots=15))
        g.loc[i, ["hs", "as_"]] = 77
        g.loc[i, "date"] = (utcnow() - timedelta(hours=3)).isoformat() + "Z"
    g.loc[up, "state"] = "FINAL"
    league.box = pd.concat([league.box, pd.DataFrame(new)])
    r = engine.run("testball")
    assert r["settled"] == len(live)
    assert engine.settle("testball") == 0
    h = {p["id"]: p for p in client.get("/api/history?league=testball&limit=200").json()["rows"]}
    for p in live:
        o = h[p["id"]]["outcome"]
        if p["player"]["id"].endswith(sat):
            assert o["result"] == "void" and o["actual"] is None
        else:
            assert o["result"] == ("hit" if (11 > p["line"]) == (p["side"] == "over") else "miss") and o["actual"] == 11
    s = client.get("/api/history/summary?league=testball").json()
    graded = [o["outcome"]["result"] for o in h.values() if o["outcome"] and o["outcome"]["result"] != "void"]
    assert s["overall"]["n"] == len(graded) and abs(s["overall"]["hit_rate"] - graded.count("hit") / len(graded)) < 1e-3
    with pytest.raises(Exception, match="immutable"):
        with session() as x:
            x.execute(update(Outcome).values(result="hit"))
