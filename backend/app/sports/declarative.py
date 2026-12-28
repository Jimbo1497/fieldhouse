"""Runs any sport from a definition entered in the "Add a Sport" screen. No code changes, no redeploy.

The definition says where the files are, which columns mean what, which stats to project and how matchups work.
Its models are trained only on that league's own games.
"""
import re
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, field_validator, model_validator

from ..core import features as F
from ..core import formula
from ..core.http import FetchError, check_url
from ..core.modeling import Feat
from ..core.module import Prepared, SportModule, Sync, stat_dicts
from ..core.spec import KEY, Capability, MarketDef, SportSpec, StatDef
from ..db import session, upsert
from ..models import Game, Injury, Player, PlayerGame, Team, TeamGame


class RawStat(BaseModel):
    key: str
    label: str = Field(min_length=1, max_length=60)
    short: str = Field(min_length=1, max_length=12)
    column: str
    parse: Literal["number", "clock"] = "number"  # clock: "18:42" becomes 18.7 minutes
    group: str = "Box score"
    percent: bool = False
    decimals: int = Field(1, ge=0, le=4)
    higher_better: bool = True

    @field_validator("key")
    @classmethod
    def _k(cls, v):
        if not KEY.match(v):
            raise ValueError(f"“{v}”: use lower-case letters, digits and _")
        return v


class AdvancedStat(BaseModel):
    key: str
    label: str
    short: str
    formula: str
    percent: bool = False
    decimals: int = 2
    higher_better: bool = True

    @field_validator("formula")
    @classmethod
    def _f(cls, v):
        formula.names(v)
        return v


class Market(BaseModel):
    key: str
    label: str
    unit: str
    min_average: float = Field(gt=0)
    positions: list[str] | None = None
    milestones: list[float] = Field(min_length=1, max_length=20)


class Connector(BaseModel):
    type: Literal["table", "none"] = "none"
    source_name: str = ""
    schedule_url: str = ""
    player_url: str = ""
    injuries_url: str = ""
    schedule_map: dict[str, str] = Field(default_factory=dict)
    player_map: dict[str, str] = Field(default_factory=dict)
    injuries_map: dict[str, str] = Field(default_factory=dict)
    final_values: list[str] = Field(default_factory=list)
    game_prefix_note: str = ""

    @field_validator("schedule_url", "player_url", "injuries_url")
    @classmethod
    def _u(cls, v):
        if v:
            try:
                check_url(fill(v, 2025))
            except FetchError as e:
                raise ValueError(str(e))
        return v


class LeagueConfig(BaseModel):
    id: str
    sport: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    event_format: Literal["teams", "field"] = "teams"  # field: golf, racing. Everyone competes in one event.
    connector: Connector = Field(default_factory=Connector)
    current_season: int = Field(ge=1990, le=2100)
    history_seasons: int = Field(3, ge=1, le=10)
    season_spans: bool = False
    exposure: str
    player_stats: list[RawStat] = Field(min_length=1, max_length=60)
    team_stats: list[str] = Field(default_factory=list)
    advanced: list[AdvancedStat] = Field(default_factory=list)
    markets: list[Market] = Field(min_length=1, max_length=20)
    position_groups: dict[str, str] = Field(default_factory=dict)
    position_labels: dict[str, str] = Field(default_factory=dict)
    blank_position: str = Field("", max_length=20)  # what an empty position means; some sources leave goalies blank
    adjust_opponent: bool = True
    adjust_absences: bool = True
    horizon_days: int = Field(3, ge=1, le=14)
    min_games: int = Field(8, ge=1, le=50)

    @field_validator("id")
    @classmethod
    def _id(cls, v):
        if not re.match(r"^[a-z][a-z0-9-]{1,30}$", v):
            raise ValueError("use lower-case letters, digits and hyphens")
        return v

    @model_validator(mode="after")
    def _links(self):
        raw = {s.key for s in self.player_stats}
        if len(raw) != len(self.player_stats):
            raise ValueError("Two player stats share a key")
        if self.exposure not in raw:
            raise ValueError(f"Playing-time stat “{self.exposure}” is not in the player stats")
        for a in self.advanced:
            miss = formula.names(a.formula) - raw
            if miss:
                raise ValueError(f"{a.label}: formula uses unknown stats {', '.join(sorted(miss))}")
            if a.key in raw:
                raise ValueError(f"{a.label}: key “{a.key}” is already a player stat")
        for m in self.markets:
            if m.key not in raw:
                raise ValueError(f"Prediction category “{m.label}” has no matching player stat “{m.key}”")
        for t in self.team_stats:
            if t not in raw:
                raise ValueError(f"Team stat “{t}” has no matching player stat")
        if self.connector.type == "table":
            c = self.connector
            need = {"game_id", "date"} | ({"home", "away"} if self.event_format == "teams" else set())
            if not c.schedule_url or not c.player_url:
                raise ValueError("The connection needs a schedule URL and a player box-score URL")
            for n, have in ((need, c.schedule_map), ({"game_id", "player_id", "player_name"} | ({"team"} if self.event_format == "teams" else set()), c.player_map)):
                miss = [x for x in sorted(n) if not have.get(x)]
                if miss:
                    raise ValueError(f"Column mapping is missing: {', '.join(miss)}")
            if c.injuries_url and not (c.injuries_map.get("player_id") and c.injuries_map.get("status")):
                raise ValueError("The injury report needs a player id column and a status column")
        return self


def fill(url: str, season: int) -> str:
    return url.replace("{season}", str(season)).replace("{season_start}", str(season - 1)).replace(
        "{season_span}", f"{season - 1}-{str(season)[2:]}")


def read_table(path, url: str) -> pd.DataFrame:
    u = url.lower().split("?")[0]
    if u.endswith(".parquet"):
        return pd.read_parquet(path)
    if u.endswith((".csv", ".csv.gz", ".tsv")):
        return pd.read_csv(path, low_memory=False, sep="\t" if u.endswith(".tsv") else ",", compression="gzip" if u.endswith(".gz") else None)
    head = open(path, "rb").read(200).lstrip()
    if head[:1] in (b"{", b"["):
        import json
        d = json.load(open(path))
        if isinstance(d, dict):  # take the longest list of records inside
            lists = [v for v in d.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
            if not lists:
                raise ValueError("The JSON holds no list of records")
            d = max(lists, key=len)
        return pd.json_normalize(d)
    if head[:4] == b"PAR1":
        return pd.read_parquet(path)
    return pd.read_csv(path, low_memory=False)


def to_number(s: pd.Series, parse: str) -> pd.Series:
    if parse == "clock":
        p = s.astype("string").str.extract(r"^\s*(\d+):(\d+)")
        v = pd.to_numeric(p[0], errors="coerce") + pd.to_numeric(p[1], errors="coerce") / 60
        return v.fillna(pd.to_numeric(s, errors="coerce")).astype(float)
    return pd.to_numeric(s, errors="coerce").astype(float)


def text_id(s: pd.Series) -> pd.Series:
    """Stable text ids: 123, 123.0 and "123" are the same thing."""
    return s.map(lambda x: None if pd.isna(x) else str(int(x)) if isinstance(x, (float, np.floating)) and float(x).is_integer() else str(x))


class DeclarativeModule(SportModule):
    recent_games = 8

    def __init__(self, c: LeagueConfig):
        self.c = c
        self.source_name = c.connector.source_name or "Custom connection"
        connected = c.connector.type == "table"
        stats = [StatDef(key=s.key, label=s.label, short=s.short, group="Role" if s.key == c.exposure else s.group, decimals=s.decimals,
                         percent=s.percent, higher_better=s.higher_better) for s in c.player_stats]
        stats += [StatDef(key=a.key, label=a.label, short=a.short, group="Advanced", decimals=a.decimals, percent=a.percent,
                          higher_better=a.higher_better, agg="formula", formula=a.formula) for a in c.advanced]
        by = {s.key: s for s in stats}
        team = [StatDef(key="score", label="Score", short="FOR"), StatDef(key="allowed", label="Score allowed", short="AGST", higher_better=False)] if c.event_format == "teams" else []
        team += [by[k].model_copy(update={"agg": "mean"}) for k in c.team_stats if k not in ("score", "allowed")]
        markets = [MarketDef(key=m.key, label=m.label, unit=m.unit, exposure=c.exposure, min_average=m.min_average, positions=m.positions,
                             milestones=m.milestones) for m in c.markets if m.key != c.exposure]
        cap = lambda n, ok, d: Capability(name=n, status="live" if ok else "missing", detail=d)  # noqa: E731
        self.spec = SportSpec(
            id=c.id, sport=c.sport, name=c.name, season_spans=c.season_spans, exposure=c.exposure, exposure_label=by[c.exposure].label, stats=stats, team_stats=team, markets=markets,
            position_groups=c.position_groups, position_labels=c.position_labels, horizon_days=c.horizon_days, min_games=c.min_games,
            headline=[c.exposure, *[m.key for m in markets]][:7], team_headline=[t.key for t in team][:5],
            capabilities=[cap("Schedule and box scores", connected, self.source_name if connected else "No data source connected yet"),
                          cap("Injury report", bool(connected and c.connector.injuries_url), "Connected" if c.connector.injuries_url else "Not connected. Predictions cannot account for injuries and carry lower certainty."),
                          cap("Starting lineups", False, "Not part of this connection")],
            model_note=f"Models are fitted only on {c.name} games.")

    @classmethod
    def from_config(cls, cfg: dict):
        return cls(LeagueConfig.model_validate(cfg))

    # ---- data
    def sync(self, sync: Sync):
        c, k = self.c, self.c.connector
        if k.type == "none":
            sync.record("connection", "—", None, "unavailable", message="No data source connected. Nothing is shown until one is.")
            return
        for y in range(c.current_season - c.history_seasons + 1, c.current_season + 1):
            su, pu = fill(k.schedule_url, y), fill(k.player_url, y)
            sync.gather(str(y), self.source_name, {
                "schedule": (su, lambda f, u=su: read_table(f, u), False),
                "player box scores": (pu, lambda f, u=pu: read_table(f, u), False),
            }, lambda fr, y=y: self._season(fr, y), freeze=y < c.current_season)
        if k.injuries_url:
            u = fill(k.injuries_url, c.current_season)
            sync.load("injuries", self.source_name, u, lambda f: read_table(f, u), self._injuries)

    def _season(self, fr, y):
        lid, k, field = self.c.id, self.c.connector, self.c.event_format == "field"
        m, pm, sch, box = k.schedule_map, k.player_map, fr["schedule"], fr["player box scores"]
        for where, d, mp in (("schedule", sch, m), ("box score", box, pm)):
            bad = [v for v in mp.values() if v and v not in d]
            if bad:
                raise ValueError(f"The {where} file has no column named {', '.join(bad)}")
        bad = [s.column for s in self.c.player_stats if s.column not in box]
        if bad:
            raise ValueError(f"The box score file has no column named {', '.join(bad)}")
        t = lambda x: f"{lid}:t{x}"  # noqa: E731
        gid = text_id(sch[m["game_id"]])
        ts = pd.to_datetime(sch[m["date"]].astype(str), utc=True, errors="coerce", format="mixed").dt.tz_localize(None)
        # A bare date has no time zone, so it must not shift to the previous evening.
        bare = sch[m["date"]].astype(str).str.fullmatch(r"\d{4}-\d{2}-\d{2}")
        local = ts.dt.tz_localize("UTC").dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d").where(~bare, ts.dt.strftime("%Y-%m-%d"))
        hs = to_number(sch[m["home_score"]], "number") if m.get("home_score") else pd.Series(np.nan, index=sch.index)
        as_ = to_number(sch[m["away_score"]], "number") if m.get("away_score") else pd.Series(np.nan, index=sch.index)
        boxed = set(text_id(box[pm["game_id"]]))
        if m.get("status") and k.final_values:
            fin = sch[m["status"]].astype(str).isin(k.final_values)
        else:
            fin = (hs.notna() & as_.notna()) if m.get("home_score") else gid.isin(boxed)
        home = pd.Series("field", index=sch.index) if field else text_id(sch[m["home"]])
        away = home if field else text_id(sch[m["away"]])
        games, teams = {}, {}
        for i in sch.index:
            if pd.isna(ts[i]) or not gid[i] or not home[i] or not away[i]:
                continue
            f = bool(fin[i])
            games[gid[i]] = dict(id=f"{lid}:{gid[i]}", league_id=lid, season=y, season_type="REG", week=None, start_time=ts[i].to_pydatetime(), game_date=local[i],
                                 home_id=t(home[i]), away_id=t(away[i]), home_score=int(hs[i]) if f and pd.notna(hs[i]) else None,
                                 away_score=int(as_[i]) if f and pd.notna(as_[i]) else None, status="final" if f else "scheduled", status_detail="Final" if f else None,
                                 venue=str(sch[m["venue"]][i])[:120] if m.get("venue") else None, meta={"event": str(sch[m["event"]][i])[:120]} if m.get("event") else {})
            for side, v in (("home", home[i]), ("away", away[i])):
                nm = str(sch[m[f"{side}_name"]][i]) if m.get(f"{side}_name") else v
                lg = sch[m[f"{side}_logo"]][i] if m.get(f"{side}_logo") else None
                ab = str(sch[m[f"{side}_abbr"]][i]) if m.get(f"{side}_abbr") else v
                teams[t(v)] = dict(id=t(v), league_id=lid, abbr=("Field" if field else ab)[:20], name=("Full field" if field else nm)[:120], color=None,
                                   logo=lg if isinstance(lg, str) and lg.startswith("https://") else None, meta=None)
        b = pd.DataFrame({"gid": text_id(box[pm["game_id"]]), "pid": text_id(box[pm["player_id"]]), "name": box[pm["player_name"]].astype(str),
                          "team": "field" if field else text_id(box[pm["team"]]),
                          "pos": box[pm["position"]].astype("string") if pm.get("position") else None})
        for s in self.c.player_stats:
            b[s.key] = to_number(box[s.column], s.parse)
        b = b[b["gid"].isin(games) & b["pid"].notna() & b["team"].notna()].drop_duplicates(["gid", "pid"])
        if b.empty:
            raise ValueError("No box-score rows match a game in the schedule. Check that both files use the same game ids.")
        adv = {a.key: formula.evaluate(a.formula, {s.key: b[s.key] for s in self.c.player_stats}) for a in self.c.advanced}
        for key, v in adv.items():
            b[key] = v if isinstance(v, pd.Series) else np.nan
        cols = [s.key for s in self.c.player_stats] + list(adv)
        st, prow, players = stat_dicts(b, {x: x for x in cols}), [], {}
        for r, s in zip(b.itertuples(), st):
            g = games[r.gid]
            team = t(r.team)
            if not field and team not in (g["home_id"], g["away_id"]):
                continue
            h = team == g["home_id"]
            pos = (self.c.blank_position or None) if r.pos is None or pd.isna(r.pos) else str(r.pos)[:20]
            on = (s.get(self.c.exposure) or 0) > 0
            prow.append(dict(game_id=g["id"], player_id=f"{lid}:{r.pid}", league_id=lid, season=y, game_date=g["game_date"], team_id=team,
                             opp_id=g["away_id"] if h else g["home_id"], is_home=h, started=None, played=on, position=pos, note=None, stats=s if on else {}))
            o = players.get(r.pid)
            if not o or o["_d"] <= g["game_date"]:
                players[r.pid] = dict(id=f"{lid}:{r.pid}", league_id=lid, name=r.name, position=pos, team_id=team, headshot=None,
                                      jersey=None, active=y == self.c.current_season, meta=None, _d=g["game_date"])
        if not prow:
            raise ValueError("Team values in the box scores never match the schedule's home or away column. Map both to the same kind of id or abbreviation.")
        trow = []
        if not field:
            sm = b.groupby(["gid", "team"])[self.c.team_stats].sum() if self.c.team_stats else None
            for x, g in games.items():
                if g["status"] != "final" or g["home_score"] is None or x not in boxed:
                    continue
                for a, o, sa, so, h in ((g["home_id"], g["away_id"], g["home_score"], g["away_score"], True), (g["away_id"], g["home_id"], g["away_score"], g["home_score"], False)):
                    s = {"score": sa, "allowed": so}
                    key = (x, a.split(":t", 1)[1])
                    if sm is not None and key in sm.index:
                        s |= {q: float(v) for q, v in sm.loc[key].items() if pd.notna(v)}
                    trow.append(dict(game_id=g["id"], team_id=a, league_id=lid, season=y, game_date=g["game_date"], opp_id=o, is_home=h, stats=s))
        for x in players.values():
            x.pop("_d")
        with session() as s:
            upsert(s, Team, list(teams.values()))
            upsert(s, Game, list(games.values()))
            upsert(s, Player, list(players.values()), protect=None if y == self.c.current_season else "active")
            upsert(s, TeamGame, trow)
            upsert(s, PlayerGame, prow)
        return {"schedule": (len(games), max(g["game_date"] for g in games.values())), "player box scores": (len(prow), max(r["game_date"] for r in prow))}

    def _injuries(self, d):
        lid, m = self.c.id, self.c.connector.injuries_map
        if m.get("as_of"):
            d = d[d[m["as_of"]].astype(str) == d[m["as_of"]].astype(str).max()]
        pid, rows = text_id(d[m["player_id"]]), {}
        as_of = str(d[m["as_of"]].iloc[0]) if m.get("as_of") and len(d) else "latest file"
        for i in d.index:
            if not pid[i]:
                continue
            st = str(d[m["status"]][i])
            low = st.lower()
            av = next((v for w, v in (("doubt", "doubtful"), ("question", "questionable"), ("day", "questionable"), ("prob", "probable"), ("out", "out"), ("inj", "out"), ("susp", "out")) if w in low), "unknown")
            rows[pid[i]] = dict(player_id=f"{lid}:{pid[i]}", league_id=lid, team_id=None, status=st[:40], availability=av,
                                injury=str(d[m["injury"]][i])[:120] if m.get("injury") else None, comment=None, as_of=as_of[:40], expected_return=None)
        with session() as s:
            s.query(Injury).filter(Injury.league_id == lid).delete()
            upsert(s, Injury, list(rows.values()))
        return len(rows), as_of

    # ---- model: this league's own rates, role, opponent and schedule effects
    def features(self, p: Prepared):
        h, u, x = p.hist, p.up, self.c.exposure
        F.add_count(h, u)
        for k in dict.fromkeys([x, *[m.key for m in self.spec.markets]]):
            F.add_level(h, u, k)
        for m in self.spec.markets:
            if self.c.adjust_opponent and self.c.event_format == "teams":
                F.add_opponent(h, u, m.key)
            else:
                h[f"{m.key}_opp"] = u[f"{m.key}_opp"] = 1.0
        F.add_rest(h, u)
        for d in (h, u):
            d["home"] = d["is_home"].astype(float)
        if self.c.adjust_absences and self.c.event_format == "teams":
            p.rotation = F.expected_rotation(h, u, f"{x}_base")
            p.absent[""] = (self.spec.exposure_label.lower(), F.add_absences(h, u, p.rotation, f"{x}_base", doubt=p.doubtful()))
        else:
            h["vac"] = u["vac"] = 0.0

    def market_features(self, m):
        k, b, x = m.key, f"{m.key}_base", f"{self.c.exposure}_base"
        f = [Feat(b, "form", b, True), *[Feat(f"{k}_e{s}", "form", b, True) for s in self.spans],
             Feat(x, "role", x, True), Feat(f"{self.c.exposure}_e5", "role", x, True), Feat("rest", "env", 3.0)]
        if self.c.event_format == "teams":
            f += [Feat("home", "env", 0.5), Feat("vac", "team"), Feat(f"{k}_opp", "opp", 1.0)]
        return f

    def limitations(self, m):
        out = ["This league runs on the general model: its own averages, playing time, opponent, rest and venue. It has no hand-built features yet."]
        if not self.c.connector.injuries_url:
            out.append("No injury feed is connected, so a player's availability is not checked.")
        return out
