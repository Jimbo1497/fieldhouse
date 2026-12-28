"""Live overlay from ESPN's public JSON: in-game scores, and same-night box scores for the NBA.

Optional. When the feed cannot be reached the release files still supply everything; only the live layer goes dark,
and the Data sources page says so.
"""
import json
from datetime import timedelta

from sqlalchemy import select

from ..db import session, utcnow
from ..models import Game
from .http import FetchError, fetch
from .module import local_date

SITE = "https://site.api.espn.com/apis/site/v2/sports"


def _json(url, age=20):
    return json.loads(fetch(url, max_age=age, retries=1).path.read_text())


def scoreboard(path: str, date: str) -> dict[str, dict]:
    out = {}
    for ev in _json(f"{SITE}/{path}/scoreboard?dates={date.replace('-', '')}").get("events", []):
        c = ev["competitions"][0]
        st = ev["status"]["type"]
        side = {t["homeAway"]: t for t in c["competitors"]}
        name = st.get("name", "")
        out[ev["id"]] = {
            "status": "postponed" if name in ("STATUS_POSTPONED", "STATUS_CANCELED") else
            {"pre": "scheduled", "in": "live", "post": "final"}[st["state"]],
            "detail": st.get("shortDetail"),
            **{f"{h}_score": int(float(side[h].get("score") or 0)) for h in ("home", "away")}}
    return out


def sync_scores(mod, sync, path):
    """Update status and score of games around today."""
    lid, today = mod.spec.id, local_date()
    yday = local_date(utcnow() - timedelta(days=1))
    url = f"{SITE}/{path}/scoreboard"
    try:
        live = {**scoreboard(path, yday), **scoreboard(path, today)}
    except FetchError as e:
        sync.record("live scores", "ESPN", url, "error", message=f"{e}. Scores update when the daily files are published.")
        return {}
    except (KeyError, ValueError, TypeError) as e:
        sync.record("live scores", "ESPN", url, "error", message=f"Unexpected response format: {type(e).__name__}")
        return {}
    with session() as s:
        for g in s.scalars(select(Game).where(Game.league_id == lid, Game.game_date.in_((yday, today)))):
            x = live.get((g.meta or {}).get("espn_id"))
            if not x or g.status == "final" or x["status"] == "scheduled":
                continue
            g.status, g.status_detail = x["status"], x["detail"]
            if x["status"] != "postponed":
                g.home_score, g.away_score = x["home_score"], x["away_score"]
    sync.record("live scores", "ESPN", url, "ok", len(live), through=today)
    return live


def sync_nba(mod, sync):
    sync_scores(mod, sync, "basketball/nba")
