import numpy as np
import pandas as pd
import pytest

from app.core import features as F
from app.core import formula
from app.core.http import FetchError, check_url
from app.core.modeling import Dist
from app.core.narrative import unsupported


def frame():
    rng = np.random.default_rng(1)
    rows = [dict(player_id=f"p{i}", game_id=f"g{d}", team_id="A" if i < 3 else "B", opp_id="B" if i < 3 else "A", season=2026, ts=pd.Timestamp("2026-01-01") + pd.Timedelta(days=d), pos="G", is_home=True, pts=float(rng.poisson(10 + i)), min=30.0)
            for d in range(30) for i in range(6)]
    return pd.DataFrame(rows)


def up_for(h):
    u = h[h["game_id"] == "g29"].drop(columns=["pts", "min"]).copy()
    u["game_id"], u["ts"] = "next", u["ts"] + pd.Timedelta(days=1)
    return u.reset_index(drop=True)


@pytest.mark.parametrize("build", [lambda h, u: F.add_level(h, u, "pts"), lambda h, u: (F.add_level(h, u, "pts"), F.add_opponent(h, u, "pts")), F.add_rest])
def test_features_never_see_the_game_being_predicted(build):
    a, b = frame(), frame()
    last = b["game_id"] == "g29"
    b.loc[last, "pts"] = 999.0
    for h in (a, b):
        build(h, up_for(h))
    made = [c for c in a.columns if c not in frame().columns]
    assert made
    pd.testing.assert_frame_equal(a[made], b[made])  # changing a game's result must not change that game's own inputs


def test_distribution_matches_simulation():
    rng = np.random.default_rng(3)
    mu = rng.uniform(4, 25, 60000)
    y = rng.negative_binomial(6, 6 / (6 + mu))
    d = Dist.fit(mu, y)
    for line in (7.5, 14.5):
        assert abs(d.over(mu, line).mean() - (y > line).mean()) < 0.01
    p = d.over(np.full(3, 12.0), np.array([4.5, 9.5, 19.5]))
    assert (np.diff(p) < 0).all() and (p > 0).all() and (p < 1).all()


def test_formula():
    assert formula.evaluate("a / (b + 2)", {"a": 6, "b": 1}) == 2
    assert np.isnan(formula.evaluate("a / b", {"a": 6, "b": 0}))
    for bad in ("__import__('os')", "a.b", "a[0]", "a ** 9", "'x'", "(lambda: 1)()", "a if b else c"):
        with pytest.raises(formula.FormulaError):
            formula.names(bad)


@pytest.mark.parametrize("url", ["http://example.com/x.csv", "https://127.0.0.1/x", "https://localhost/x", "https://169.254.169.254/latest", "https://10.0.0.5/x", "https://[::1]/x", "https://db.internal/x", "file:///etc/passwd", "https://u:p@example.com/x"])
def test_blocks_private_addresses(url):
    with pytest.raises(FetchError):
        check_url(url)


def test_narrative_rejects_unsupported_numbers():
    ev = '{"projection": 24.31, "probability": 0.637}'
    assert unsupported("Projected 24.3, a 63.7% or roughly 64% chance.", ev) == []
    assert unsupported("He scored 41 last night.", ev) == [41]


def test_questionable_returning_player_counts_half():
    h = frame()
    h = h[~((h["player_id"] == "p0") & h["game_id"].isin([f"g{d}" for d in range(24, 30)]))].reset_index(drop=True)  # out for six games
    h["w"] = 10.0
    out = {}
    for doubt in ((), ("p0",)):
        u = up_for(frame())
        rot = {("next", t): set(g["player_id"]) for t, g in u.groupby("team_id")}
        F.add_absences(h.copy(), u, rot, "w", doubt=doubt)
        out[doubt] = u.loc[u["team_id"] == "A", "vac"].iloc[0]
    sure, maybe = out[()], out[("p0",)]
    assert sure < -5 and sure < maybe < 0 + 5  # a certain return takes more from team-mates than an uncertain one


def test_a_call_needs_a_fair_line_and_a_real_shift():
    from app.core.modeling import edge_call
    #            real over  trivially likely under  no shift  too unlikely  real under
    p = np.array([0.66,      0.18,                   0.62,     0.55,         0.35])
    n = np.array([0.52,      0.28,                   0.60,     0.40,         0.48])
    assert edge_call(p, n).tolist() == [True, False, False, False, True]
    assert edge_call(p, n, over_only=True).tolist() == [True, False, False, False, False]


def test_live_scores_update_open_games_only(client, league, monkeypatch, tmp_path):
    """Shape taken from ESPN's scoreboard; a finished game is never rewritten."""
    import json
    from app.core import espn, registry
    from app.core.http import Fetched
    from app.core.module import Sync, local_date
    from app.db import session, upsert
    from app.models import Game
    today = local_date()
    base = dict(league_id="nba", season=2027, season_type="REG", week=None, start_time=None, game_date=today, home_id="a", away_id="b", status_detail=None, venue=None)
    with session() as s:
        upsert(s, Game, [dict(base, id="nba:x1", home_score=None, away_score=None, status="scheduled", meta={"espn_id": "1"}), dict(base, id="nba:x2", home_score=90, away_score=80, status="final", meta={"espn_id": "2"})])
    ev = lambda i, st: {"id": i, "status": {"type": {"name": "X", "state": st, "shortDetail": "Q3 4:10"}}, "competitions": [{"competitors": [{"homeAway": "home", "score": "55"}, {"homeAway": "away", "score": "60"}]}]}  # noqa: E731
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"events": [ev("1", "in"), ev("2", "in")]}))
    monkeypatch.setattr(espn, "fetch", lambda *a, **k: Fetched(f, True, None))
    espn.sync_scores(registry.get("nba"), Sync("nba"), "basketball/nba")
    with session() as s:
        a, b = s.get(Game, "nba:x1"), s.get(Game, "nba:x2")
        assert (a.status, a.home_score, a.away_score, a.status_detail) == ("live", 55, 60, "Q3 4:10")
        assert (b.status, b.home_score) == ("final", 90)


def test_calls_pause_when_the_back_test_misses_its_claim():
    from app.core.modeling import paused
    assert paused({"n": 207, "hit_rate": 0.531, "expected": 0.630})
    assert not paused({"n": 20, "hit_rate": 0.50, "expected": 0.63})  # too few to tell
    assert not paused({"n": 4000, "hit_rate": 0.634, "expected": 0.657})
    assert not paused({"n": 0, "hit_rate": None, "expected": None}) and not paused(None)


def test_new_statistics_do_not_undo_the_roster(client):
    from app.db import session, upsert
    from app.models import Player
    row = dict(id="nfl:t1", league_id="nfl", name="A", position="QB", team_id="nfl:KC", headshot=None, jersey="1", active=True, meta={"roster_status": "ACT"})
    stats = row | dict(active=False, meta=None, jersey=None, team_id="nfl:NYJ")
    with session() as s:
        upsert(s, Player, [row])
        upsert(s, Player, [stats, stats | {"id": "nfl:t2"}], protect="active")
        a, b = s.get(Player, "nfl:t1"), s.get(Player, "nfl:t2")
        assert (a.active, a.team_id, a.jersey, a.meta) == (True, "nfl:KC", "1", {"roster_status": "ACT"}) and b.active is False
        s.query(Player).filter(Player.league_id == "nfl").delete()
