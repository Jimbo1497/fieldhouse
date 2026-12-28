"""Tests run on a throwaway database. Set TEST_DATABASE_URL to run the same tests on PostgreSQL."""
import os
import tempfile

T = tempfile.mkdtemp(prefix="fieldhouse-test-")
os.environ.update(DATABASE_URL=os.getenv("TEST_DATABASE_URL", f"sqlite:///{T}/t.db"), DATA_DIR=T, ADMIN_TOKEN="test-token", ENABLE_SCHEDULER="false", STARTER_LEAGUES="false", SITE_PASSWORD="", REQUIRE_LOGIN="false",
                  ANTHROPIC_API_KEY="", THE_ODDS_API_KEY="", SPORTSGAMEODDS_API_KEY="", API_RATE_PER_MINUTE="100000")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from datetime import timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

from app.db import utcnow  # noqa: E402

ADMIN = {"X-Admin-Token": "test-token"}
TEAMS = [f"T{i}" for i in range(8)]


def synthetic():
    """Made-up league with a known truth: usage differs by player and team T0 concedes 40% more."""
    rng = np.random.default_rng(7)
    now = utcnow().replace(hour=0, minute=0, second=0)
    games, box = [], []
    skill = {f"{t}p{i}": rng.uniform(8, 24) for t in TEAMS for i in range(7)}
    for season, start in ((2025, now - timedelta(days=500)), (2026, now - timedelta(days=130))):
        for d in range(65):
            order = rng.permutation(8)
            for g in range(4):
                h, a = TEAMS[order[2 * g]], TEAMS[order[2 * g + 1]]
                gid, sc, day = f"{season}{d:03d}{g}", {h: 0, a: 0}, start + timedelta(days=2 * d)
                for t, o in ((h, a), (a, h)):
                    for i in range(7):
                        if rng.random() < 0.06:
                            continue
                        mins = float(np.clip(rng.normal(30 - 2 * i, 3), 6, 44))
                        pts = int(rng.poisson(skill[f"{t}p{i}"] * mins / 30 * (1.4 if o == "T0" else 1.0)))
                        sc[t] += pts
                        box.append(dict(season=season, game=gid, pid=f"{t}p{i}", name=f"Player {t} {i}", team=t, pos="GFC"[i % 3], minutes=f"{int(mins)}:{int(mins % 1 * 60):02d}", points=pts, shots=pts + int(rng.poisson(4))))
                games.append(dict(season=season, game=gid, date=(day + timedelta(hours=23)).isoformat() + "Z", home=h, away=a, hs=sc[h], as_=sc[a], state="FINAL"))
    for g in range(4):
        games.append(dict(season=2026, game=f"next{g}", date=(utcnow() + timedelta(hours=20)).isoformat() + "Z", home=TEAMS[2 * g], away=TEAMS[2 * g + 1], hs=None, as_=None, state="PRE"))
    return pd.DataFrame(games), pd.DataFrame(box)


CONFIG = dict(
    id="testball", sport="Testball", name="Test League", current_season=2026, history_seasons=2, exposure="min", min_games=5,
    connector=dict(type="table", source_name="Synthetic", schedule_url="https://data.example.com/games_{season}.csv", player_url="https://data.example.com/box_{season}.csv",
                   schedule_map=dict(game_id="game", date="date", home="home", away="away", home_score="hs", away_score="as_", status="state"),
                   player_map=dict(game_id="game", player_id="pid", player_name="name", team="team", position="pos"), final_values=["FINAL"]),
    player_stats=[dict(key="min", label="Minutes", short="MIN", column="minutes", parse="clock"), dict(key="pts", label="Points", short="PTS", column="points"),
                  dict(key="shots", label="Shots", short="SH", column="shots")],
    team_stats=["shots"], advanced=[dict(key="eff", label="Efficiency", short="EFF", formula="pts / shots", percent=True)],
    markets=[dict(key="pts", label="Points", unit="points", min_average=3, milestones=[5, 8, 10, 12, 15, 20, 25])])


class Source:
    """Stands in for the network."""
    def __init__(self, d: Path):
        self.dir, self.games, self.box = d, *synthetic()
        self.fail = False

    def fetch(self, url, **k):
        from app.core.http import FetchError, Fetched
        if self.fail:
            raise FetchError("HTTP 503 from data.example.com", 503)
        name = url.rsplit("/", 1)[1]
        d = self.games if name.startswith("games") else self.box
        f = self.dir / name
        d[d["season"] == int(name.split("_")[1][:4])].to_csv(f, index=False)
        return Fetched(f, True, utcnow())


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def league(client, tmp_path_factory):
    """Added through the public admin API, then loaded, trained and projected."""
    from app.core import engine, module
    src = Source(tmp_path_factory.mktemp("src"))
    module.fetch = src.fetch
    import app.main as main
    started = main.start_job
    main.start_job = lambda *a, **k: None
    r = client.post("/api/admin/leagues", json=CONFIG, headers=ADMIN)
    main.start_job = started
    assert r.status_code == 201, r.text
    src.first = engine.run("testball")
    assert src.first["ok"], src.first
    return src
