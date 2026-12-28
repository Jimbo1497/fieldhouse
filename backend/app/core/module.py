"""The contract every sport implements. Nothing outside a module knows how a sport's data or models work."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import select, text

from ..config import settings
from ..db import engine, session, upsert, utcnow
from ..models import Game, Injury, Player, PlayerGame, SourceSync, Team
from .http import FetchError, fetch
from .modeling import Feat
from .spec import MarketDef, SportSpec

OUT = ("out", "doubtful")


def local_date(dt: datetime | None = None) -> str:
    dt = dt or utcnow()
    return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(settings().display_timezone)).date().isoformat()


def clean(v):
    """JSON-safe number: NaN and infinity become null, never a made-up zero."""
    if v is None:
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else round(float(v), 4)
    return None if v is pd.NaT else v


def mean_or_none(v):
    v = [x for x in v if x is not None]
    return round(sum(v) / len(v), 4) if v else None


def stat_dicts(df: pd.DataFrame, cols: dict[str, str]) -> list[dict]:
    """Rows of {stat key: value} from {stat key: column}. Missing values are left out."""
    have = {k: c for k, c in cols.items() if c in df}
    arr = {k: pd.to_numeric(df[c], errors="coerce").to_numpy(float) for k, c in have.items()}
    return [{k: round(float(a[i]), 4) for k, a in arr.items() if np.isfinite(a[i])} for i in range(len(df))]


class Sync:
    """Handed to a module while it pulls data. Records provenance for each dataset, including failures."""
    def __init__(self, league_id: str, force=False):
        self.league, self.force, self.changed = league_id, force, False
        with session() as s:
            self.prev = {r.dataset: (r.status, r.url) for r in s.scalars(
                select(SourceSync).where(SourceSync.league_id == league_id))}

    def record(self, dataset, source, url, status, rows=0, message=None, updated=None, through=None):
        with session() as s:
            row = dict(league_id=self.league, dataset=dataset, source=source, url=url, status=status, rows=rows,
                       message=message, source_updated=updated, data_through=through, checked_at=utcnow())
            old = s.get(SourceSync, (self.league, dataset))
            if status in ("error", "unchanged") and old:  # keep what we knew about the last good load
                row.update(rows=old.rows, data_through=old.data_through,
                           source_updated=updated or old.source_updated)
            upsert(s, SourceSync, [row])

    def load(self, dataset, source, url, reader, writer, *, optional=False, freeze=False, max_age=0):
        """Download → parse → store. `writer(df)` returns (rows, data_through). Skips files that did not change."""
        done = self.prev.get(dataset, ("", ""))
        loaded = done[0] in ("ok", "unchanged") and done[1] == url
        if freeze and loaded and not self.force:
            return
        f = None
        try:
            f = fetch(url, max_age=max_age)
            if not f.changed and loaded and not self.force:
                self.record(dataset, source, url, "unchanged", updated=f.updated)
                return
            rows, through = writer(reader(f.path))
            self.changed = True
            self.record(dataset, source, url, "ok", rows, updated=f.updated, through=through)
        except FetchError as e:
            if optional and e.status == 404:
                self.record(dataset, source, url, "unavailable", message="Not published by the source for this season")
            else:
                self.record(dataset, source, url, "error", message=str(e))
        except Exception as e:  # a malformed file must not take other datasets down
            self.record(dataset, source, url, "error", message=f"{type(e).__name__}: {e}"[:500])

    def gather(self, group, source, files, build, *, freeze=False):
        """Several files that only make sense together. files: {dataset: (url, reader, optional)}.
        `build(frames)` stores rows and returns {dataset: (rows, data_through)}."""
        keys = {d: f"{d} {group}" for d in files}
        have = {d: self.prev.get(k, ("", ""))[0] in ("ok", "unchanged", "unavailable") for d, k in keys.items()}
        if freeze and all(have.values()) and not self.force:
            return
        got, fresh, bad = {}, self.force or not all(have.values()), False
        for d, (url, _, optional) in files.items():
            try:
                got[d] = fetch(url)
                fresh |= got[d].changed
            except FetchError as e:
                miss = optional and e.status == 404
                bad |= not optional
                self.record(keys[d], source, url, "unavailable" if miss else "error",
                            message="Not published by the source for this season" if miss else str(e))
        if bad:
            return
        if not fresh:
            for d, f in got.items():
                self.record(keys[d], source, files[d][0], "unchanged", updated=f.updated)
            return
        try:
            info = build({d: files[d][1](f.path) for d, f in got.items()})
            self.changed = True
            for d, f in got.items():
                n, through = info.get(d, (0, None))
                self.record(keys[d], source, files[d][0], "ok", n, updated=f.updated, through=through)
        except Exception as e:
            import logging
            logging.getLogger("fieldhouse.sync").exception("%s %s", self.league, group)
            for d in got:
                self.record(keys[d], source, files[d][0], "error", message=f"{type(e).__name__}: {e}"[:500])


@dataclass
class Prepared:
    hist: pd.DataFrame           # played player-games, oldest first
    up: pd.DataFrame             # one row per available player per upcoming game
    team_hist: pd.DataFrame
    games: dict[str, dict]       # upcoming games
    teams: dict[str, dict]
    players: dict[str, dict]
    injuries: dict[str, dict]
    skipped: list[dict] = field(default_factory=list)
    # exposure stat -> (unit, {(game, team): [(player_id, opportunity delta)]}); "" is the default
    absent: dict = field(default_factory=dict)
    rotation: dict = field(default_factory=dict)  # (game, team) -> players assumed to take part

    def doubtful(self) -> set[str]:
        return {k for k, i in self.injuries.items() if i["availability"] == "questionable"}


def read_games(table: str, league: str) -> pd.DataFrame:
    df = pd.read_sql(text(f"SELECT * FROM {table} WHERE league_id = :l"), engine, params={"l": league})
    if df.empty:
        return df
    st = [json.loads(x) if isinstance(x, str) else x for x in df.pop("stats")]
    df = pd.concat([df, pd.DataFrame.from_records(st, index=df.index)], axis=1)
    for c in ("is_home", "played", "started"):
        if c in df:
            df[c] = df[c].astype("boolean").fillna(False).astype(bool)
    return df


class SportModule(ABC):
    spec: SportSpec
    score_stat = "score"
    rating_half_life, rating_ridge = 45.0, 3.0
    team_projections: list[str] = []     # further team stats to project
    recent_games = 10                     # a player must have appeared in the team's last N games
    spans = (5, 10, 20)                   # recent-form windows used by the models; must include 10
    next_game_only = False                # weekly sports: do not project past a team's next game
    source_name = "—"
    added_stats: tuple[str, ...] = ()     # stats introduced after release: older databases reload once to fill them

    # ---- data -------------------------------------------------------------------------------------------------
    @abstractmethod
    def sync(self, sync: Sync) -> None: ...

    # ---- model ------------------------------------------------------------------------------------------------
    @abstractmethod
    def features(self, p: Prepared) -> None:
        """Add pre-game feature columns to p.hist and p.up using this sport's own logic."""

    @abstractmethod
    def market_features(self, m: MarketDef) -> list[Feat]: ...

    def eligible(self, m: MarketDef, d: pd.DataFrame) -> pd.Series:
        ok = (d[f"{m.key}_base"] >= 0.6 * m.min_average) & (d["n_prior"] >= 5)
        if m.positions:
            ok &= d["pos"].isin(m.positions)
        return ok

    def extra_evidence(self, p: Prepared, row, m: MarketDef, ph: pd.DataFrame) -> list[dict]:
        """Sport-specific facts for the explanation: [{label, value, detail, tone}]"""
        return []

    def missing_stats(self) -> bool:
        """True when games were stored before a statistic existed, so the files need reading again."""
        if not self.added_stats:
            return False
        with session() as s:
            q = select(PlayerGame.stats).where(PlayerGame.league_id == self.spec.id, PlayerGame.played)
            for order in (PlayerGame.season.asc(), PlayerGame.season.desc()):
                rows = list(s.scalars(q.order_by(order).limit(200)))
                if rows and any(all(k not in r for r in rows) for k in self.added_stats):
                    return True
        return False

    def limitations(self, m: MarketDef) -> list[str]:
        return []

    # ---- shared preparation -----------------------------------------------------------------------------------
    def prepare(self) -> Prepared | None:
        lid = self.spec.id
        pg, tg = read_games("player_games", lid), read_games("team_games", lid)
        if pg.empty:
            return None
        now = utcnow()
        with session() as s:
            row = lambda o: {c.name: getattr(o, c.name) for c in o.__table__.columns}  # noqa: E731
            games = {g.id: row(g) for g in s.scalars(select(Game).where(Game.league_id == lid))}
            teams = {t.id: row(t) for t in s.scalars(select(Team).where(Team.league_id == lid))}
            players = {x.id: row(x) for x in s.scalars(select(Player).where(Player.league_id == lid))}
            inj = {i.player_id: row(i) for i in s.scalars(select(Injury).where(Injury.league_id == lid))}
        start = {k: g["start_time"] or datetime.fromisoformat(g["game_date"]) for k, g in games.items()}
        if tg.empty:  # field events such as golf have no team results
            tg = pd.DataFrame(columns=["game_id", "team_id", "opp_id", "season", "game_date", "is_home"])
        for d in (pg, tg):
            d["ts"] = pd.to_datetime(d["game_id"].map(start).fillna(pd.to_datetime(d["game_date"])))
        pg["pos_raw"] = pg["position"].fillna(pg["player_id"].map(lambda i: (players.get(i) or {}).get("position")))
        grp = self.spec.position_groups
        # A player's matchup group is the one they are listed at most recently, so it never flips between games.
        hist = pg[pg["played"]].sort_values(["ts", "game_id"], kind="stable").reset_index(drop=True)
        last_pos = hist.dropna(subset=["pos_raw"]).groupby("player_id")["pos_raw"].last()
        hist["pos"] = hist["player_id"].map(last_pos).map(lambda x: grp.get(x, x if x else "ALL")).fillna("ALL")
        for sd in self.spec.stats:
            if sd.key not in hist:
                hist[sd.key] = np.nan
        tg = tg.sort_values("ts", kind="stable").reset_index(drop=True)

        end = now + timedelta(days=self.spec.horizon_days)
        nxt = {k: g for k, g in games.items()
               if g["status"] == "scheduled" and g["start_time"] and now < g["start_time"] <= end}
        if self.next_game_only:
            first = {}
            for k, g in sorted(nxt.items(), key=lambda x: x[1]["start_time"]):
                first.setdefault(g["home_id"], k), first.setdefault(g["away_id"], k)
            nxt = {k: g for k, g in nxt.items() if first[g["home_id"]] == k and first[g["away_id"]] == k}
        season = max((g["season"] for g in nxt.values()), default=int(hist["season"].max()))
        # Who is on each team right now and has a current role?
        seen = hist[hist["season"] == season].groupby("player_id").agg(team=("team_id", "last"), ts=("ts", "max"))
        cut = {t: d["ts"].drop_duplicates().nlargest(self.recent_games).min()
               for t, d in tg[tg["season"] == season].groupby("team_id")}
        roster: dict[str, list] = {}
        for pid, team, ts in seen.itertuples():
            pl = players.get(pid)
            if pl and pl["active"] and (pl["team_id"] or team) == team and ts >= cut.get(team, ts):
                roster.setdefault(team, []).append(pid)
        rows, skipped = [], []
        for gid, g in nxt.items():
            for team, opp, home in ((g["home_id"], g["away_id"], True), (g["away_id"], g["home_id"], False)):
                if not home and team == opp:
                    continue  # field event: one shared entry list
                for pid in roster.get(team, []):
                    i = inj.get(pid)
                    if i and i["availability"] in OUT:
                        skipped.append({"game_id": gid, "team_id": team, "player_id": pid,
                                        "name": players[pid]["name"],
                                        "reason": f"{i['status']}" + (f" ({i['injury']})" if i["injury"] else "")
                                                  + f", per report {i['as_of']}"})
                        continue
                    rows.append(dict(game_id=gid, player_id=pid, season=g["season"], game_date=g["game_date"],
                                     ts=g["start_time"], team_id=team, opp_id=opp, is_home=home))
        if nxt and len(seen) and not rows and not skipped:
            # A broken roster file must not look like "nobody is playing" and withdraw every prediction.
            raise ValueError("No current players were found for the upcoming games, so earlier predictions were kept. Check the roster source.")
        up = pd.DataFrame(rows, columns=["game_id", "player_id", "season", "game_date", "ts", "team_id", "opp_id",
                                         "is_home"])
        up["ts"] = pd.to_datetime(up["ts"]).astype(hist["ts"].dtype)
        up["pos"] = up["player_id"].map(hist.groupby("player_id")["pos"].last())
        p = Prepared(hist, up, tg, nxt, teams, players, inj, skipped)
        self.features(p)
        if p.rotation and len(up):
            keep = [r.player_id in p.rotation[(r.game_id, r.team_id)] for r in up.itertuples()]
            for r, k in zip(up.itertuples(), keep):
                if not k:
                    skipped.append({"game_id": r.game_id, "team_id": r.team_id, "player_id": r.player_id,
                                    "name": players[r.player_id]["name"], "reason": "Outside the expected rotation"})
            p.up = up[keep].reset_index(drop=True)
        return p


def per_game(spec_stats, df: pd.DataFrame) -> dict[str, list]:
    """Formula stats for each game on its own, whole columns at a time. {stat key: values aligned to df}"""
    from .formula import evaluate, names
    out = {}
    for sd in spec_stats:
        if sd.agg == "formula":
            need = names(sd.formula)
            if need <= set(df.columns):
                v = pd.Series(evaluate(sd.formula, {k: pd.to_numeric(df[k], errors="coerce") for k in need}), index=df.index)
                out[sd.key] = [clean(x) for x in v.astype(float)]
            else:
                out[sd.key] = [None] * len(df)
    return out


def aggregate(spec_stats, df: pd.DataFrame) -> dict:
    """Combine games the way each stat's definition says: rates from totals, never averages of averages."""
    from .formula import evaluate

    out = {}
    if df.empty:
        return out
    num = df.select_dtypes("number")
    sums = num.sum(min_count=1)
    for sd in spec_stats:
        try:
            if sd.agg == "formula":
                v = evaluate(sd.formula, {k: float(x) for k, x in sums.items()})
            elif sd.key not in num:
                v = None
            elif sd.agg == "weighted" and sd.weight in num:
                k = num[sd.key].notna() & (num[sd.weight] > 0)
                v = np.average(num[sd.key][k], weights=num[sd.weight][k]) if k.any() else None
            else:
                v = num[sd.key].mean()
        except (KeyError, ZeroDivisionError):
            v = None
        out[sd.key] = clean(v)
    return out
