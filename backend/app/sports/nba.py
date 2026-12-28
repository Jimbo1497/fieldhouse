"""NBA module. Data: sportsdataverse releases of ESPN box scores, schedules and injury reports."""
import pandas as pd

from ..core import features as F
from ..core.modeling import Feat
from ..core.module import Prepared, SportModule, Sync, local_date, stat_dicts
from ..core.spec import Capability, MarketDef, SportSpec, StatDef
from ..config import settings
from ..db import session, upsert
from ..models import Game, Injury, Player, PlayerGame, Team, TeamGame

BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
SRC = "sportsdataverse (ESPN)"

RAW = dict(min="minutes", pts="points", reb="rebounds", oreb="offensive_rebounds", dreb="defensive_rebounds",
           ast="assists", stl="steals", blk="blocks", tpm="three_point_field_goals_made",
           tpa="three_point_field_goals_attempted", fgm="field_goals_made", fga="field_goals_attempted",
           ftm="free_throws_made", fta="free_throws_attempted", tov="turnovers", pf="fouls", pm="plus_minus",
           usg="usg", reb_pct="reb_pct", ast_pct="ast_pct", on_ortg="t_ortg", on_drtg="t_drtg", on_pace="t_pace",
           pra="pra", pr="pr", pa="pa", ra="ra")
S = StatDef
ADV = "Advanced"
SPEC = SportSpec(
    id="nba", sport="Basketball", name="NBA", season_spans=True, exposure="min", exposure_label="Minutes",
    stats=[
        S(key="min", label="Minutes", short="MIN", group="Role"),
        S(key="pts", label="Points", short="PTS"), S(key="reb", label="Rebounds", short="REB"),
        S(key="ast", label="Assists", short="AST"), S(key="stl", label="Steals", short="STL"),
        S(key="blk", label="Blocks", short="BLK"), S(key="tpm", label="Three-pointers made", short="3PM"),
        S(key="tpa", label="Three-point attempts", short="3PA"),
        S(key="tov", label="Turnovers", short="TOV", higher_better=False),
        S(key="oreb", label="Offensive rebounds", short="OREB"), S(key="dreb", label="Defensive rebounds", short="DREB"),
        S(key="fga", label="Field goal attempts", short="FGA"), S(key="fta", label="Free throw attempts", short="FTA"),
        S(key="pf", label="Fouls", short="PF", higher_better=False), S(key="pm", label="Plus/minus", short="+/-"),
        S(key="pra", label="Points + rebounds + assists", short="PRA"),
        S(key="pr", label="Points + rebounds", short="P+R", group="Combinations"),
        S(key="pa", label="Points + assists", short="P+A", group="Combinations"),
        S(key="ra", label="Rebounds + assists", short="R+A", group="Combinations"),
        S(key="usg", label="Usage rate", short="USG%", group=ADV, percent=True, agg="weighted", weight="min"),
        S(key="ts", label="True shooting", short="TS%", group=ADV, percent=True, agg="formula",
          formula="pts / (2 * (fga + 0.44 * fta))"),
        S(key="efg", label="Effective field goal", short="eFG%", group=ADV, percent=True, agg="formula",
          formula="(fgm + 0.5 * tpm) / fga"),
        S(key="reb_pct", label="Rebound percentage", short="REB%", group=ADV, percent=True, agg="weighted", weight="min"),
        S(key="ast_pct", label="Assist percentage", short="AST%", group=ADV, percent=True, agg="weighted", weight="min"),
        S(key="on_ortg", label="Team offensive rating in games played", short="ORTG", group=ADV, agg="weighted", weight="min",
          note="Whole-team rating in games the player appeared in. On/off-court splits are not in the box-score source."),
        S(key="on_drtg", label="Team defensive rating in games played", short="DRTG", group=ADV, agg="weighted", weight="min",
          higher_better=False, note="Whole-team rating in games the player appeared in."),
        S(key="on_pace", label="Team pace in games played", short="PACE", group=ADV, agg="weighted", weight="min"),
    ],
    team_stats=[
        S(key="score", label="Points", short="PTS"), S(key="allowed", label="Points allowed", short="OPP", higher_better=False),
        S(key="ortg", label="Offensive rating", short="ORTG", group=ADV), S(key="drtg", label="Defensive rating", short="DRTG", group=ADV, higher_better=False),
        S(key="pace", label="Pace", short="PACE", group=ADV),
        S(key="reb", label="Rebounds", short="REB"), S(key="ast", label="Assists", short="AST"),
        S(key="tov", label="Turnovers", short="TOV", higher_better=False), S(key="tpm", label="Threes made", short="3PM"),
        S(key="stl", label="Steals", short="STL"), S(key="blk", label="Blocks", short="BLK"),
        S(key="efg", label="Effective field goal", short="eFG%", group=ADV, percent=True),
        S(key="oreb_pct", label="Offensive rebound rate", short="OREB%", group=ADV, percent=True),
        S(key="paint", label="Points in the paint", short="PAINT"),
    ],
    markets=[
        MarketDef(key="min", label="Minutes", unit="minutes", exposure="min", min_average=8, milestones=[20, 25, 30, 35], calls=False),
        MarketDef(key="pts", label="Points", unit="points", exposure="min", min_average=7, milestones=[5, 8, 10, 12, 15, 18, 20, 22, 25, 30, 35]),
        MarketDef(key="reb", label="Rebounds", unit="rebounds", exposure="min", min_average=3, milestones=[2, 3, 4, 5, 6, 7, 8, 10, 12, 14]),
        MarketDef(key="ast", label="Assists", unit="assists", exposure="min", min_average=2, milestones=[2, 3, 4, 5, 6, 7, 8, 10, 12]),
        MarketDef(key="tpm", label="Three-pointers", unit="threes", exposure="min", min_average=1, milestones=[1, 2, 3, 4, 5]),
        MarketDef(key="pra", label="Pts + Reb + Ast", unit="points, rebounds and assists combined", exposure="min", min_average=14, milestones=[10, 15, 20, 25, 30, 35, 40, 45, 50]),
        MarketDef(key="pr", label="Pts + Reb", unit="points and rebounds combined", exposure="min", min_average=10, milestones=[10, 15, 20, 25, 30, 35, 40]),
        MarketDef(key="pa", label="Pts + Ast", unit="points and assists combined", exposure="min", min_average=10, milestones=[10, 15, 20, 25, 30, 35, 40]),
        MarketDef(key="ra", label="Reb + Ast", unit="rebounds and assists combined", exposure="min", min_average=5, milestones=[4, 6, 8, 10, 12, 15, 18]),
        MarketDef(key="stl", label="Steals", unit="steals", exposure="min", min_average=0.8, milestones=[1, 2, 3], over_only=True),
        MarketDef(key="blk", label="Blocks", unit="blocks", exposure="min", min_average=0.8, milestones=[1, 2, 3], over_only=True),
        MarketDef(key="tov", label="Turnovers", unit="turnovers", exposure="min", min_average=1.5, milestones=[1, 2, 3, 4]),
    ],
    position_groups={"PG": "G", "SG": "G", "G": "G", "SF": "F", "PF": "F", "F": "F", "C": "C"},
    position_labels={"G": "guards", "F": "forwards", "C": "centers"},
    horizon_days=2, min_games=8,
    headline=["pts", "reb", "ast", "tpm", "min", "usg", "ts"], team_headline=["score", "allowed", "ortg", "drtg", "pace"],
    capabilities=[
        Capability(name="Box scores and schedules", status="live", detail="Every game, usually published the morning after it is played."),
        Capability(name="Injury report", status="live", detail="Daily league injury report with status, body part and expected return."),
        Capability(name="Starting lineups", status="partial", detail="Projected from recent starts and the injury report. Confirmed lineups are not published in free data."),
        Capability(name="Individual defender matchups", status="missing", detail="Needs player-tracking data. Matchups use what each defence allows to guards, forwards and centers instead."),
        Capability(name="On/off-court ratings", status="missing", detail="Needs lineup-level data. Team ratings in games played are shown instead."),
    ],
    model_note="Points come from minutes, usage and pace; each category has its own model trained only on NBA games.",
)


class NBA(SportModule):
    spec = SPEC
    added_stats = ("pr", "pa", "ra")
    rating_half_life, rating_ridge = 40.0, 2.0
    team_projections = ["ortg", "pace", "reb", "ast", "tpm"]
    source_name = SRC
    lid = "nba"

    def current_season(self):
        y, m = map(int, local_date().split("-")[:2])
        return y + 1 if m >= 10 else y

    # ---- data
    def sync(self, sync: Sync):
        cur = self.current_season()
        rd = pd.read_parquet
        for y in range(cur - settings().history_seasons + 1, cur + 1):
            sync.gather(str(y), SRC, {
                "schedule": (f"{BASE}/espn_nba_schedules/nba_schedule_{y}.parquet", rd, False),
                "team box": (f"{BASE}/espn_nba_team_boxscores/team_box_{y}.parquet", rd, False),
                "player box": (f"{BASE}/espn_nba_player_boxscores/player_box_{y}.parquet", rd, False),
            }, lambda fr, y=y: self._season(fr, y, y == cur), freeze=y < cur)
        sync.load("injuries", SRC, f"{BASE}/espn_nba_injuries/injuries_{cur}.parquet", rd, self._injuries, optional=True)
        if settings().enable_espn:
            from ..core import espn
            espn.sync_nba(self, sync)

    def tid(self, x):
        return f"nba:t{int(x)}"

    def _season(self, fr, y, current):
        sch, tb, pb = fr["schedule"], fr["team box"], fr["player box"]
        nba = lambda d, *c: d[pd.concat([pd.to_numeric(d[x], errors="coerce").between(1, 30) for x in c], axis=1).all(axis=1)]  # noqa: E731
        sch = nba(sch, "home_id", "away_id")
        sch = sch[sch["season_type"].isin([2, 3, 5])]
        when = pd.to_datetime(sch["date"], utc=True).dt.tz_localize(None)
        games, teams = [], {}
        for r, ts in zip(sch.itertuples(), when):
            st = {"STATUS_FINAL": "final", "STATUS_SCHEDULED": "scheduled", "STATUS_POSTPONED": "postponed",
                  "STATUS_CANCELED": "postponed"}.get(r.status_type_name, "live")
            fin = st == "final"
            games.append(dict(
                id=f"nba:{r.id}", league_id="nba", season=y, season_type={2: "REG", 3: "POST", 5: "PLAYIN"}[r.season_type],
                week=None, start_time=ts.to_pydatetime(), game_date=str(r.game_date)[:10], home_id=self.tid(r.home_id),
                away_id=self.tid(r.away_id), home_score=int(r.home_score) if fin else None,
                away_score=int(r.away_score) if fin else None, status=st, status_detail=r.status_type_detail if fin else None,
                venue=r.venue_full_name if isinstance(r.venue_full_name, str) else None,
                meta={"neutral": bool(r.neutral_site), "espn_id": str(r.id),
                      "tv": r.broadcast if isinstance(r.broadcast, str) and r.broadcast else None}))
            if current:
                for h in ("home", "away"):
                    g = lambda k: getattr(r, f"{h}_{k}")  # noqa: E731,B023
                    teams[self.tid(g("id"))] = dict(id=self.tid(g("id")), league_id="nba", abbr=g("abbreviation"),
                                                    name=g("display_name"), color=f"#{g('color')}", logo=g("logo"), meta=None)
        valid = {g["id"] for g in games}
        pb = pb.dropna(subset=["athlete_id", "athlete_display_name"])  # a few source rows have no player
        tb, pb = nba(tb, "team_id", "opponent_team_id").copy(), nba(pb, "team_id", "opponent_team_id").copy()
        for d in (tb, pb):
            d["gid"] = "nba:" + d["game_id"].astype(str)
        tb, pb = tb[tb["gid"].isin(valid)], pb[pb["gid"].isin(valid)]
        # Possessions are estimated from the box score and averaged over both teams.
        mins = pb.groupby(["gid", "team_id"])["minutes"].sum().rename("tm_min").reset_index()
        tb = tb.merge(mins, on=["gid", "team_id"], how="left")
        tb["p0"] = tb["field_goals_attempted"] - tb["offensive_rebounds"] + tb["total_turnovers"] + 0.44 * tb["free_throws_attempted"]
        o = tb[["gid", "team_id", "p0", "defensive_rebounds", "total_rebounds"]].rename(columns={
            "team_id": "opponent_team_id", "p0": "p1", "defensive_rebounds": "o_dreb", "total_rebounds": "o_reb"})
        tb = tb.merge(o, on=["gid", "opponent_team_id"], how="inner")
        tb["poss"] = (tb["p0"] + tb["p1"]) / 2
        tb["ortg"], tb["drtg"] = 100 * tb["team_score"] / tb["poss"], 100 * tb["opponent_team_score"] / tb["poss"]
        tb["pace"] = 48 * tb["poss"] / (tb["tm_min"].where(tb["tm_min"] > 200, 240) / 5)
        tb["efg"] = (tb["field_goals_made"] + 0.5 * tb["three_point_field_goals_made"]) / tb["field_goals_attempted"]
        tb["oreb_pct"] = tb["offensive_rebounds"] / (tb["offensive_rebounds"] + tb["o_dreb"])
        ts = stat_dicts(tb, dict(score="team_score", allowed="opponent_team_score", ortg="ortg", drtg="drtg", pace="pace",
                                 reb="total_rebounds", ast="assists", tov="total_turnovers", tpm="three_point_field_goals_made",
                                 stl="steals", blk="blocks", efg="efg", oreb_pct="oreb_pct", paint="points_in_paint"))
        trows = [dict(game_id=r.gid, team_id=self.tid(r.team_id), league_id="nba", season=y, game_date=str(r.game_date)[:10],
                      opp_id=self.tid(r.opponent_team_id), is_home=r.team_home_away == "home", stats=s)
                 for r, s in zip(tb.itertuples(), ts)]
        t = tb[["gid", "team_id", "tm_min", "field_goals_attempted", "free_throws_attempted", "total_turnovers",
                "field_goals_made", "total_rebounds", "o_reb", "ortg", "drtg", "pace"]].rename(
            columns=lambda c: c if c in ("gid", "team_id") else f"t_{c}")
        pb = pb.merge(t, on=["gid", "team_id"], how="left")
        mn, tm5 = pb["minutes"].where(pb["minutes"] > 0), pb["t_tm_min"] / 5
        pb["usg"] = (pb["field_goals_attempted"] + 0.44 * pb["free_throws_attempted"] + pb["turnovers"]) * tm5 / (
            mn * (pb["t_field_goals_attempted"] + 0.44 * pb["t_free_throws_attempted"] + pb["t_total_turnovers"]))
        pb["reb_pct"] = pb["rebounds"] * tm5 / (mn * (pb["t_total_rebounds"] + pb["t_o_reb"]))
        den = mn / tm5 * pb["t_field_goals_made"] - pb["field_goals_made"]
        pb["ast_pct"] = (pb["assists"] / den.where(den > 0.5)).clip(0, 1)
        pb["pra"] = pb["points"] + pb["rebounds"] + pb["assists"]
        pb["pr"], pb["pa"], pb["ra"] = pb["points"] + pb["rebounds"], pb["points"] + pb["assists"], pb["rebounds"] + pb["assists"]
        played = (~pb["did_not_play"].astype(bool)) & (pb["minutes"].fillna(0) > 0)
        ps = stat_dicts(pb, RAW)
        prows, players = [], {}
        for r, s, pl in zip(pb.itertuples(), ps, played):
            pid = f"nba:{int(r.athlete_id)}"
            pos = r.athlete_position_abbreviation if isinstance(r.athlete_position_abbreviation, str) else None
            prows.append(dict(game_id=r.gid, player_id=pid, league_id="nba", season=y, game_date=str(r.game_date)[:10],
                              team_id=self.tid(r.team_id), opp_id=self.tid(r.opponent_team_id), is_home=r.home_away == "home",
                              started=bool(r.starter), played=bool(pl), position=pos,
                              note=r.reason if not pl and isinstance(r.reason, str) else None, stats=s if pl else {}))
            old = players.get(pid)
            if not old or old["_d"] <= str(r.game_date):
                jersey = r.athlete_jersey if isinstance(r.athlete_jersey, str) else None
                players[pid] = dict(id=pid, league_id="nba", name=r.athlete_display_name, position=pos, team_id=self.tid(r.team_id),
                                    headshot=r.athlete_headshot_href if isinstance(r.athlete_headshot_href, str) else None,
                                    jersey=jersey, active=current, meta=None, _d=str(r.game_date))
        for x in players.values():
            x.pop("_d")
        with session() as s:
            upsert(s, Team, list(teams.values()))
            upsert(s, Game, games)
            upsert(s, Player, list(players.values()), protect=None if current else "active")
            upsert(s, TeamGame, trows)
            upsert(s, PlayerGame, prows)
        through = max((r["game_date"] for r in prows), default=None)
        return {"schedule": (len(games), max(g["game_date"] for g in games)), "team box": (len(trows), through),
                "player box": (len(prows), through)}

    def _injuries(self, d):
        d = d.assign(as_of=d["as_of_date"].astype(str))
        d = d[d["as_of"] == d["as_of"].max()].dropna(subset=["athlete_id"]).drop_duplicates("athlete_id", keep="last")
        rows = [dict(player_id=f"nba:{int(r.athlete_id)}", league_id="nba", team_id=self.tid(r.team_id), status=r.status,
                     availability={"Out": "out", "Suspension": "out", "Doubtful": "doubtful", "Day-To-Day": "questionable",
                                   "Questionable": "questionable", "Probable": "probable"}.get(r.status, "unknown"),
                     injury=" ".join(x for x in (r.detail_side if r.detail_side != "Not Specified" else None, r.detail_type,
                                                 r.detail_detail if r.detail_detail != "Not Specified" else None) if isinstance(x, str)) or None,
                     comment=r.short_comment if isinstance(r.short_comment, str) else None, as_of=r.as_of,
                     expected_return=r.detail_return_date if isinstance(r.detail_return_date, str) else None)
                for r in d.itertuples()]
        with session() as s:
            s.query(Injury).filter(Injury.league_id == "nba").delete()
            upsert(s, Injury, rows)
        return len(rows), d["as_of"].max()

    # ---- model
    def features(self, p: Prepared):
        h, u = p.hist, p.up
        F.add_count(h, u)
        for c in ("min", "pts", "reb", "ast", "tpm", "pra", "pr", "pa", "ra", "stl", "blk", "tov", "usg", "fga", "tpa"):
            F.add_level(h, u, c, spans=self.spans)
        for c in ("pts", "reb", "ast", "tpm", "pra", "pr", "pa", "ra", "stl", "blk", "tov"):
            F.add_opponent(h, u, c, span=15, shrink=6)
        h["min_opp"] = u["min_opp"] = 1.0
        F.add_team_level(h, u, p.team_hist, "pace", "pace_own")
        F.add_team_level(h, u, p.team_hist, "pace", "pace_opp", side="opp_id")
        F.add_team_level(h, u, p.team_hist, "drtg", "drtg_opp", side="opp_id")
        self.pace_mean, self.drtg_mean = float(p.team_hist["pace"].mean()), float(p.team_hist["drtg"].mean())
        for d in (h, u):
            d["pace_env"] = (d["pace_own"] + d["pace_opp"]) / 2
            d["home"] = d["is_home"].astype(float)
        F.add_rest(h, u)
        for d in (h, u):
            d["b2b"] = (d["rest"] < 1.6).astype(float)
        p.rotation = F.expected_rotation(h, u, "min_base")
        p.absent[""] = ("minutes", F.add_absences(h, u, p.rotation, "min_base", window=10, by={"G": "G", "F": "F", "C": "C"}, prefix="vac", doubt=p.doubtful()))
        for d in (h, u):
            d["vac_pos"] = d["vac_G"].where(d["pos"] == "G", d["vac_F"].where(d["pos"] == "F", d["vac_C"]))

    def market_features(self, m: MarketDef):
        k, b = m.key, f"{m.key}_base"
        f = [Feat(b, "form", b, True)] + [Feat(f"{k}_e{s}", "form", b, True) for s in self.spans]
        if k != "min":
            f += [Feat("min_base", "role", "min_base", True)] + [Feat(f"min_e{s}", "role", "min_base", True) for s in (5, 20)]
            f += [Feat(f"{k}_opp", "opp", 1.0), Feat("drtg_opp", "opp", self.drtg_mean), Feat("pace_env", "env", self.pace_mean)]
        if k in ("pts", "pra", "pr", "pa", "ra", "ast", "tov"):
            f += [Feat("usg_base", "form", "usg_base", True), Feat("usg_e10", "form", "usg_base", True)]
        if k == "pts":
            f += [Feat("fga_e10", "form", "fga_base", True)]
        if k == "tpm":
            f += [Feat("tpa_e10", "form", "tpa_base", True), Feat("tpa_base", "form", "tpa_base", True)]
        return f + [Feat("vac", "team"), Feat("vac_pos", "team"), Feat("home", "env", 0.5), Feat("b2b", "env"), Feat("rest", "env", 2.0)]

    def extra_evidence(self, p, r, m, ph):
        out = []
        pace = r.pace_env - self.pace_mean
        out.append(dict(label="Expected pace", value=f"{r.pace_env:.1f}", detail=f"{abs(pace):.1f} possessions {'above' if pace >= 0 else 'below'} the average of the last four seasons", tone="up" if pace > 1 else "down" if pace < -1 else "flat"))
        d = r.drtg_opp - self.drtg_mean
        out.append(dict(label="Opponent defensive rating, last 10", value=f"{r.drtg_opp:.1f}", detail=f"{abs(d):.1f} {'worse' if d > 0 else 'better'} than average", tone="up" if d > 1.5 else "down" if d < -1.5 else "flat"))
        out.append(dict(label="Usage rate, last 10", value=f"{r.usg_e10 * 100:.1f}%", detail=f"season blend {r.usg_base * 100:.1f}%", tone="up" if r.usg_e10 > r.usg_base * 1.05 else "down" if r.usg_e10 < r.usg_base * 0.95 else "flat"))
        if r.b2b:
            out.append(dict(label="Schedule", value="Back-to-back", detail="Second game in two nights", tone="down"))
        ph = ph.tail(5)
        out.append(dict(label="Starts in last 5 games", value=f"{int(ph['started'].sum())} of {len(ph)}", detail="Used to project the lineup", tone="flat"))
        return out

    def limitations(self, m):
        return ["Individual defender assignments are not in this data. The matchup reflects what the opponent allows to the player's position group.",
                "Minutes can change quickly in a one-sided game or with foul trouble."]
