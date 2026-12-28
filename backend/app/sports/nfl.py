"""NFL module. Data: nflverse releases (official play-by-play, snap counts, PFR charting, injury reports)."""
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from ..config import settings
from ..core import features as F
from ..core.modeling import Feat
from ..core.module import Prepared, SportModule, Sync, local_date, stat_dicts
from ..core.spec import Capability, MarketDef, SportSpec, StatDef
from ..db import session, upsert
from ..models import Game, Injury, Player, PlayerGame, Team, TeamGame

BASE = "https://github.com/nflverse/nflverse-data/releases/download"
SRC = "nflverse"
S = StatDef
ADV, USE = "Advanced", "Usage"
SKILL = ("QB", "RB", "WR", "TE")
SPEC = SportSpec(
    id="nfl", sport="Football", name="NFL", exposure="snap_pct", exposure_label="Snap share",
    stats=[
        S(key="pass_yds", label="Passing yards", short="PASS YDS", group="Passing"),
        S(key="pass_td", label="Passing touchdowns", short="PASS TD", group="Passing"),
        S(key="cmp", label="Completions", short="CMP", group="Passing"), S(key="att", label="Pass attempts", short="ATT", group="Passing"),
        S(key="ints", label="Interceptions", short="INT", group="Passing", higher_better=False),
        S(key="rush_yds", label="Rushing yards", short="RUSH YDS", group="Rushing"), S(key="car", label="Rushing attempts", short="CAR", group="Rushing"),
        S(key="rec_yds", label="Receiving yards", short="REC YDS", group="Receiving"), S(key="rec", label="Receptions", short="REC", group="Receiving"),
        S(key="tgt", label="Targets", short="TGT", group="Receiving"),
        S(key="rec_long", label="Longest reception", short="LNG REC", group="Receiving"),
        S(key="rush_long", label="Longest rush", short="LNG RUSH", group="Rushing"),
        S(key="td", label="Touchdowns (rush + receiving)", short="TD", group="Scoring", decimals=2),
        S(key="snap_pct", label="Snap share", short="SNAP%", group=USE, percent=True),
        S(key="tgt_share", label="Target share", short="TGT%", group=USE, percent=True),
        S(key="ay_share", label="Air yards share", short="AY%", group=USE, percent=True),
        S(key="rz_opp", label="Red-zone targets + carries", short="RZ", group=USE),
        S(key="epa_play", label="EPA per opportunity", short="EPA/OPP", group=ADV, decimals=2, agg="formula",
          formula="epa_total / opps", note="Expected points added per dropback, carry or target."),
        S(key="cpoe", label="Completion % over expected", short="CPOE", group=ADV, agg="weighted", weight="att"),
        S(key="pressure_pct", label="Pressure rate faced", short="PRESS%", group=ADV, percent=True, agg="weighted", weight="att", higher_better=False),
        S(key="ypc", label="Yards per carry", short="YPC", group=ADV, agg="formula", formula="rush_yds / car"),
        S(key="ypt", label="Yards per target", short="YPT", group=ADV, agg="formula", formula="rec_yds / tgt"),
        S(key="yprr", label="Yards per route run (estimate)", short="YPRR", group=ADV, decimals=2, agg="formula", formula="routed_yds / routes",
          note="Routes are estimated as team dropbacks the player was on the field for. The participation file is published after the season, so the current season shows no value."),
    ],
    team_stats=[
        S(key="score", label="Points", short="PTS"), S(key="allowed", label="Points allowed", short="OPP", higher_better=False),
        S(key="pass_yds", label="Passing yards", short="PASS"), S(key="rush_yds", label="Rushing yards", short="RUSH"),
        S(key="off_epa", label="Offensive EPA per play", short="OFF EPA", group=ADV, decimals=3), S(key="def_epa", label="EPA per play allowed", short="DEF EPA", group=ADV, decimals=3, higher_better=False),
        S(key="def_pass_epa", label="EPA per dropback allowed", short="PASS D", group=ADV, decimals=3, higher_better=False),
        S(key="def_rush_epa", label="EPA per rush allowed", short="RUSH D", group=ADV, decimals=3, higher_better=False),
        S(key="def_pressure", label="Pressure rate generated", short="PRESS%", group=ADV, percent=True),
        S(key="success", label="Success rate", short="SUCC%", group=ADV, percent=True), S(key="pass_rate", label="Pass rate", short="PASS%", group=ADV, percent=True),
        S(key="plays", label="Offensive plays", short="PLAYS"), S(key="sacks", label="Sacks", short="SACK"), S(key="tov", label="Giveaways", short="TO", higher_better=False),
    ],
    markets=[
        MarketDef(key="att", label="Pass attempts", unit="attempts", exposure="att", min_average=15, positions=["QB"], milestones=[20, 25, 30, 35, 40], calls=False),
        MarketDef(key="car", label="Rushing attempts", unit="carries", exposure="car", min_average=4, positions=["RB", "QB"], milestones=[3, 5, 8, 10, 12, 15, 18, 20]),
        MarketDef(key="tgt", label="Targets", unit="targets", exposure="tgt", min_average=2.5, positions=["WR", "TE", "RB"], milestones=[2, 3, 4, 5, 6, 8, 10]),
        MarketDef(key="pass_yds", label="Passing yards", unit="yards", exposure="att", min_average=120, positions=["QB"], milestones=[150, 175, 200, 225, 250, 275, 300]),
        MarketDef(key="pass_td", label="Passing touchdowns", unit="touchdowns", exposure="att", min_average=0.8, positions=["QB"], milestones=[1, 2, 3]),
        MarketDef(key="cmp", label="Completions", unit="completions", exposure="att", min_average=12, positions=["QB"], milestones=[15, 18, 20, 22, 25]),
        MarketDef(key="ints", label="Interceptions", unit="interceptions", exposure="att", min_average=0.4, positions=["QB"], milestones=[1, 2]),
        MarketDef(key="rush_yds", label="Rushing yards", unit="yards", exposure="car", min_average=18, positions=["RB", "QB"], milestones=[15, 25, 40, 50, 60, 75, 100]),
        MarketDef(key="rec_yds", label="Receiving yards", unit="yards", exposure="tgt", min_average=18, positions=["WR", "TE", "RB"], milestones=[15, 25, 40, 50, 60, 75, 100]),
        MarketDef(key="rec", label="Receptions", unit="receptions", exposure="tgt", min_average=2, positions=["WR", "TE", "RB"], milestones=[2, 3, 4, 5, 6, 7, 8]),
        MarketDef(key="rec_long", label="Longest reception", unit="yards", exposure="tgt", min_average=9, positions=["WR", "TE", "RB"], milestones=[10, 15, 20, 25, 30, 40]),
        MarketDef(key="rush_long", label="Longest rush", unit="yards", exposure="car", min_average=6, positions=["RB", "QB"], milestones=[5, 8, 10, 12, 15, 20, 25]),
        MarketDef(key="td", label="Touchdowns", unit="touchdowns", exposure="snap_pct", min_average=0.3, positions=["RB", "WR", "TE", "QB"], milestones=[1, 2], over_only=True),
    ],
    position_groups={"FB": "RB", "HB": "RB"}, position_labels={"QB": "quarterbacks", "RB": "running backs", "WR": "wide receivers", "TE": "tight ends"},
    windows=[3, 5, 10, 15], horizon_days=7, min_games=5,
    headline=["pass_yds", "rush_yds", "rec_yds", "rec", "td", "snap_pct", "epa_play"], team_headline=["score", "allowed", "off_epa", "def_epa", "def_pressure"],
    capabilities=[
        Capability(name="Play-by-play, box scores, snaps", status="live", detail="Published within a day or so of each game."),
        Capability(name="Injury reports", status="live", detail="Official game statuses. The report for a week appears from Wednesday to Friday of that week."),
        Capability(name="Starting quarterbacks", status="live", detail="Expected starter listed with the schedule."),
        Capability(name="Pressure rate", status="live", detail="Pro Football Reference charting."),
        Capability(name="Yards per route run", status="partial", detail="Available for finished seasons only; route participation is released after the season."),
        Capability(name="Individual cornerback matchups", status="missing", detail="Shadow coverage is not in free data. Matchups use what each defence allows to the position."),
    ],
    model_note="Volume (attempts, carries, targets) and game script drive every category; models are trained only on NFL games.",
)
PSTAT = dict(pass_yds="passing_yards", pass_td="passing_tds", cmp="completions", att="attempts", ints="passing_interceptions",
             rush_yds="rushing_yards", car="carries", rec_yds="receiving_yards", rec="receptions", tgt="targets", td="td", rec_long="rec_long", rush_long="rush_long",
             tgt_share="target_share", ay_share="air_yards_share", cpoe="passing_cpoe", snap_pct="offense_pct", snaps="offense_snaps",
             epa_total="epa_total", opps="opps", rz_opp="rz_opp", pressure_pct="times_pressured_pct", routes="routes",
             routed_yds="routed_yds", sacked="sacks_suffered", pass_epa="passing_epa")
PBP = ["game_id", "season_type", "posteam", "defteam", "pass", "rush", "epa", "success", "yardline_100", "receiver_player_id",
       "rusher_player_id", "receiving_yards", "rushing_yards", "two_point_attempt", "play_id", "qb_dropback", "interception", "fumble_lost"]


def csv(p):
    return pd.read_csv(p, low_memory=False)


class NFL(SportModule):
    spec = SPEC
    spans = (3, 5, 10)
    rating_half_life, rating_ridge = 100.0, 4.0
    team_projections = ["pass_yds", "rush_yds", "plays"]
    next_game_only = True
    added_stats = ("rec_long", "rush_long")
    recent_games = 4
    source_name = SRC

    def current_season(self):
        y, m = map(int, local_date().split("-")[:2])
        return y if m >= 8 else y - 1

    # ---- data
    def sync(self, sync: Sync):
        cur = self.current_season()
        first = cur - settings().history_seasons + 1
        sync.load("teams", SRC, f"{BASE}/teams/teams_colors_logos.csv", csv, self._teams, max_age=86400 * 7)
        sync.load("schedule", SRC, f"{BASE}/schedules/games.csv", csv, lambda d: self._games(d, first))
        for y in range(first, cur + 1):
            sync.gather(str(y), SRC, {
                "player weeks": (f"{BASE}/stats_player/stats_player_week_{y}.parquet", pd.read_parquet, False),
                "snap counts": (f"{BASE}/snap_counts/snap_counts_{y}.parquet", pd.read_parquet, True),
                "play-by-play": (f"{BASE}/pbp/play_by_play_{y}.parquet", lambda f: pd.read_parquet(f, columns=PBP), False),
                "pressure charting": (f"{BASE}/pfr_advstats/advstats_week_pass_{y}.csv", csv, True),
                "participation": (f"{BASE}/pbp_participation/pbp_participation_{y}.parquet", self._read_part, True),
                "player ids": (f"{BASE}/players/players.csv", lambda f: csv(f)[["gsis_id", "pfr_id", "display_name", "position"]], False),
            }, lambda fr, y=y: self._season(fr, y), freeze=y < cur)
        sync.load("rosters", SRC, f"{BASE}/weekly_rosters/roster_weekly_{cur}.csv", csv, self._rosters)
        sync.load("injuries", SRC, f"{BASE}/injuries/injuries_{cur}.csv", csv, lambda d: self._injuries(d, cur), optional=True)
        if settings().enable_espn:
            from ..core import espn
            espn.sync_scores(self, sync, "football/nfl")

    @staticmethod
    def _read_part(f):
        cols = set(pq.read_schema(f).names)
        g = "nflverse_game_id" if "nflverse_game_id" in cols else "game_id"
        return pd.read_parquet(f, columns=[g, "play_id", "offense_players"]).rename(columns={g: "game_id"})

    def _teams(self, d):
        d = d[~d["team_abbr"].isin(["LAR", "OAK", "SD", "STL"])]
        with session() as s:
            upsert(s, Team, [dict(id=f"nfl:{r.team_abbr}", league_id="nfl", abbr=r.team_abbr, name=r.team_name, color=r.team_color,
                                  logo=r.team_logo_espn, meta={"conf": r.team_conf, "division": r.team_division}) for r in d.itertuples()])
        return len(d), None

    def _games(self, d, first):
        d = d[d["season"] >= first]
        t = pd.to_datetime(d["gameday"] + " " + d["gametime"].fillna("13:00")).dt.tz_localize("America/New_York").dt.tz_convert("UTC").dt.tz_localize(None)
        num = lambda x: None if pd.isna(x) else float(x)  # noqa: E731
        txt = lambda x: x if isinstance(x, str) else None  # noqa: E731
        rows = []
        for r, ts in zip(d.itertuples(), t):
            fin = pd.notna(r.home_score)
            rows.append(dict(
                id=f"nfl:{r.game_id}", league_id="nfl", season=int(r.season), season_type=r.game_type, week=int(r.week), start_time=ts.to_pydatetime(),
                game_date=r.gameday, home_id=f"nfl:{r.home_team}", away_id=f"nfl:{r.away_team}", home_score=int(r.home_score) if fin else None,
                away_score=int(r.away_score) if fin else None, status="final" if fin else "scheduled", status_detail="Final" if fin else None, venue=r.stadium,
                meta=dict(neutral=r.location == "Neutral", spread=num(r.spread_line), total=num(r.total_line), roof=txt(r.roof), temp=num(r.temp), wind=num(r.wind),
                          home_qb=txt(r.home_qb_id), away_qb=txt(r.away_qb_id), home_qb_name=txt(r.home_qb_name), away_qb_name=txt(r.away_qb_name),
                          home_rest=num(r.home_rest), away_rest=num(r.away_rest), espn_id=None if pd.isna(r.espn) else str(int(r.espn)))))
        with session() as s:
            upsert(s, Game, rows)
        return len(rows), max((x["game_date"] for x in rows if x["status"] == "final"), default=None)

    def _season(self, fr, y):
        w, ids = fr["player weeks"], fr["player ids"].dropna(subset=["gsis_id"])
        w = w[w["position"].isin(["QB", "RB", "FB", "WR", "TE"])].copy()
        # The weekly file omits players who were on the field but recorded nothing. Those zeros matter, so add them from snaps.
        if "snap counts" in fr:
            sn = fr["snap counts"].merge(ids[["pfr_id", "gsis_id"]].dropna(), left_on="pfr_player_id", right_on="pfr_id")
            sn = sn[(sn["offense_snaps"] > 0) & sn["position"].isin(["QB", "RB", "FB", "WR", "TE", "HB"])].drop_duplicates(["game_id", "gsis_id"])
            w = w.merge(sn[["game_id", "gsis_id", "offense_snaps", "offense_pct", "player", "position", "team", "opponent"]].rename(
                columns={"gsis_id": "player_id", "position": "s_pos", "team": "s_team"}), on=["game_id", "player_id"], how="outer")
            add = w["player_display_name"].isna()
            w.loc[add, "player_display_name"], w.loc[add, "position"] = w["player"], w["s_pos"]
            w.loc[add, "team"], w.loc[add, "opponent_team"] = w["s_team"], w["opponent"]
            cnt = [c for c in ("passing_yards", "passing_tds", "completions", "attempts", "passing_interceptions", "rushing_yards", "carries", "receiving_yards", "receptions", "targets", "target_share", "air_yards_share", "rushing_tds", "receiving_tds", "passing_epa", "rushing_epa", "receiving_epa", "sacks_suffered")]
            w.loc[add, cnt] = 0.0
        pb = fr["play-by-play"]
        play = pb[pb["two_point_attempt"].fillna(0) == 0]  # kneel-downs included: they count as rushes officially
        pb = pb[((pb["pass"] == 1) | (pb["rush"] == 1)) & pb["posteam"].notna() & (pb["posteam"] != "")]
        rz = pb[pb["yardline_100"] <= 20]
        z = pd.concat([rz.groupby(["game_id", c]).size().rename_axis(["game_id", "player_id"]) for c in ("receiver_player_id", "rusher_player_id")]).groupby(level=[0, 1]).sum().rename("rz_opp")
        w = w.merge(z.reset_index(), on=["game_id", "player_id"], how="left")
        w["rz_opp"] = w["rz_opp"].fillna(0)
        for who, yds, name, n in (("receiver_player_id", "receiving_yards", "rec_long", "receptions"), ("rusher_player_id", "rushing_yards", "rush_long", "carries")):
            top = play.dropna(subset=[who, yds]).groupby(["game_id", who])[yds].max().rename(name).rename_axis(["game_id", "player_id"])
            w = w.merge(top.reset_index(), on=["game_id", "player_id"], how="left")
            w[name] = w[name].where(w[n].fillna(0) > 0, 0.0)  # no catches or carries: the longest is zero
        w["td"] = w["rushing_tds"].fillna(0) + w["receiving_tds"].fillna(0)
        w["epa_total"] = w[["passing_epa", "rushing_epa", "receiving_epa"]].sum(axis=1)
        w["opps"] = w["attempts"].fillna(0) + w["sacks_suffered"].fillna(0) + w["carries"].fillna(0) + w["targets"].fillna(0)
        press = None
        if "pressure charting" in fr:
            pr = fr["pressure charting"].merge(ids[["pfr_id", "gsis_id"]].dropna(), left_on="pfr_player_id", right_on="pfr_id")
            w = w.merge(pr[["game_id", "gsis_id", "times_pressured_pct"]].drop_duplicates(["game_id", "gsis_id"]).rename(columns={"gsis_id": "player_id"}), on=["game_id", "player_id"], how="left")
            press = fr["pressure charting"].groupby(["game_id", "opponent"])["times_pressured"].sum()
        if "participation" in fr:
            pa = fr["participation"].merge(pb.loc[pb["qb_dropback"] == 1, ["game_id", "play_id"]], on=["game_id", "play_id"])
            pa = pa.assign(player_id=pa["offense_players"].fillna("").str.split(";")).explode("player_id")
            w = w.merge(pa.groupby(["game_id", "player_id"]).size().rename("routes").reset_index(), on=["game_id", "player_id"], how="left")
            w.loc[~w["position"].isin(["WR", "TE", "RB"]), "routes"] = np.nan
            w["routed_yds"] = w["receiving_yards"].where(w["routes"].notna())
        with session() as s:
            gm = {g.id: g for g in s.query(Game).filter(Game.league_id == "nfl", Game.season == y)}
        w["gid"] = "nfl:" + w["game_id"].astype(str)
        w = w[w["gid"].isin(gm) & w["player_id"].astype(str).str.startswith("00-")]
        st, rows, players = stat_dicts(w, PSTAT), [], {}
        for r, s_ in zip(w.itertuples(), st):
            g, team = gm[r.gid], f"nfl:{r.team}"
            home = g.home_id == team
            qb = (g.meta or {}).get("home_qb" if home else "away_qb")
            pos = {"FB": "RB", "HB": "RB"}.get(r.position, r.position)
            rows.append(dict(game_id=r.gid, player_id=f"nfl:{r.player_id}", league_id="nfl", season=y, game_date=g.game_date, team_id=team, opp_id=f"nfl:{r.opponent_team}",
                             is_home=home, started=(r.player_id == qb) if pos == "QB" else None, played=True, position=pos, note=None, stats=s_))
            players[r.player_id] = dict(id=f"nfl:{r.player_id}", league_id="nfl", name=r.player_display_name, position=pos, team_id=team,
                                        headshot=r.headshot_url if isinstance(r.headshot_url, str) else None, jersey=None, active=False, meta=None)
        # team rows from play-by-play
        a = pb.groupby(["game_id", "posteam", "defteam"])
        t = a.agg(plays=("epa", "size"), off_epa=("epa", "mean"), success=("success", "mean"), pass_rate=("pass", "mean"),
                  drops=("qb_dropback", "sum"), tov=("interception", "sum"), fum=("fumble_lost", "sum")).reset_index()
        t["tov"] += t["fum"]
        for c, k in (("pass", "pe"), ("rush", "re")):
            t = t.merge(pb[pb[c] == 1].groupby(["game_id", "posteam"])["epa"].mean().rename(k).reset_index(), on=["game_id", "posteam"], how="left")
        yd = w.groupby(["game_id", "team"])[["passing_yards", "rushing_yards", "sacks_suffered"]].sum().reset_index().rename(columns={"team": "posteam", "passing_yards": "py", "rushing_yards": "ry", "sacks_suffered": "sk"})
        t = t.merge(yd, on=["game_id", "posteam"], how="left")
        o = t[["game_id", "posteam", "off_epa", "pe", "re", "drops", "sk"]].rename(columns={"posteam": "defteam", "off_epa": "def_epa", "pe": "def_pass_epa", "re": "def_rush_epa", "drops": "o_drops", "sk": "sacks"})
        t = t.merge(o, on=["game_id", "defteam"], how="left")
        t["def_pressure"] = [np.nan if press is None else press.get((g, tm), np.nan) for g, tm in zip(t["game_id"], t["posteam"])] / t["o_drops"].replace(0, np.nan)
        ts = stat_dicts(t, dict(pass_yds="py", rush_yds="ry", off_epa="off_epa", def_epa="def_epa", def_pass_epa="def_pass_epa", def_rush_epa="def_rush_epa",
                                def_pressure="def_pressure", success="success", pass_rate="pass_rate", plays="plays", sacks="sacks", tov="tov"))
        trows = []
        for r, s_ in zip(t.itertuples(), ts):
            g = gm.get(f"nfl:{r.game_id}")
            if not g:
                continue
            home = g.home_id == f"nfl:{r.posteam}"
            if g.home_score is not None:
                s_["score"], s_["allowed"] = (g.home_score, g.away_score) if home else (g.away_score, g.home_score)
            trows.append(dict(game_id=g.id, team_id=f"nfl:{r.posteam}", league_id="nfl", season=y, game_date=g.game_date, opp_id=f"nfl:{r.defteam}", is_home=home, stats=s_))
        with session() as s:
            # The roster file decides who is active and where. Statistics must not undo it when only they have changed.
            upsert(s, Player, list(players.values()), protect="active")
            upsert(s, PlayerGame, rows)
            upsert(s, TeamGame, trows)
        th = max(x["game_date"] for x in rows)
        return {k: (len(rows) if k == "player weeks" else len(v), th if k != "player ids" else None) for k, v in fr.items()}

    def _rosters(self, d):
        d = d[d["position"].isin(["QB", "RB", "FB", "WR", "TE"])].dropna(subset=["gsis_id"]).sort_values("week")
        d = d.drop_duplicates("gsis_id", keep="last")
        rows = [dict(id=f"nfl:{r.gsis_id}", league_id="nfl", name=r.full_name, position="RB" if r.position == "FB" else r.position, team_id=f"nfl:{r.team}",
                     headshot=r.headshot_url if isinstance(r.headshot_url, str) else None, jersey=None if pd.isna(r.jersey_number) else str(int(r.jersey_number)),
                     active=r.status in ("ACT", "INA", "RES", "DEV"), meta={"roster_status": r.status, "roster_week": int(r.week)}) for r in d.itertuples()]
        with session() as s:
            s.query(Player).filter(Player.league_id == "nfl").update({"active": False})
            upsert(s, Player, rows)
        return len(rows), f"Week {int(d['week'].max())}"

    def _injuries(self, d, y):
        d = d.dropna(subset=["gsis_id"]).sort_values("week").drop_duplicates("gsis_id", keep="last")
        wk = int(d["week"].max())
        d = d[(d["week"] >= wk - 1) & d["report_status"].isin(["Out", "Doubtful", "Questionable"])]
        with session() as s:
            weeks = dict(s.query(Game.id, Game.week).filter(Game.league_id == "nfl", Game.season == y))
            since = {}
            for pid, gid in s.query(PlayerGame.player_id, PlayerGame.game_id).filter(PlayerGame.league_id == "nfl", PlayerGame.season == y):
                since[pid] = max(since.get(pid, 0), weeks.get(gid, 0))
            res = [p for p in s.query(Player).filter(Player.league_id == "nfl") if (p.meta or {}).get("roster_status") == "RES"]
        rows = {}
        for r in d.itertuples():
            pid = f"nfl:{r.gsis_id}"
            if since.get(pid, 0) >= r.week:
                continue  # has played since that report
            rows[pid] = dict(player_id=pid, league_id="nfl", team_id=f"nfl:{r.team}", status=r.report_status, availability=r.report_status.lower(),
                             injury=r.report_primary_injury if isinstance(r.report_primary_injury, str) else None,
                             comment=r.practice_status if isinstance(r.practice_status, str) else None, as_of=f"Week {int(r.week)}", expected_return=None)
        for p in res:
            rows[p.id] = dict(player_id=p.id, league_id="nfl", team_id=p.team_id, status="Reserve list", availability="out", injury=(rows.get(p.id) or {}).get("injury"),
                              comment="On a reserve list (such as injured reserve) and not eligible to play", as_of=f"Week {p.meta['roster_week']}", expected_return=None)
        with session() as s:
            s.query(Injury).filter(Injury.league_id == "nfl").delete()
            upsert(s, Injury, list(rows.values()))
        return len(rows), f"Week {wk}"

    # ---- model
    def features(self, p: Prepared):
        h, u = p.hist, p.up
        with session() as s:
            meta = {g.id: (g.meta or {}, g.home_id) for g in s.query(Game).filter(Game.league_id == "nfl")}

        def ctx(d):
            m = [meta[g][0] for g in d["game_id"]]
            sp, tot = np.array([x.get("spread") or 0.0 for x in m]), np.array([x.get("total") or 44.5 for x in m])
            fav = np.where(d["is_home"], sp, -sp)  # positive when this player's team is favoured
            d["spread"], d["implied"] = fav, (tot + fav) / 2
            d["home"] = d["is_home"].astype(float)
            d["dome"] = [float((x.get("roof") or "") in ("dome", "closed")) for x in m]
            d["wind"] = [x["wind"] if x.get("wind") is not None else (0.0 if (x.get("roof") or "") in ("dome", "closed") else 8.0) for x in m]
            d["bye"] = [float((x.get("home_rest" if h_ else "away_rest") or 7) >= 11) for x, h_ in zip(m, d["is_home"])]
            d["rest"] = [float(min(x.get("home_rest" if h_ else "away_rest") or 7, 14)) for x, h_ in zip(m, d["is_home"])]
            d["qb_id"] = [f"nfl:{x.get('home_qb' if h_ else 'away_qb')}" for x, h_ in zip(m, d["is_home"])]
            d["is_qb1"] = d["player_id"] == d["qb_id"]
        ctx(h), ctx(u)
        # Quarterback passing numbers only describe starts, so relief appearances do not drag averages down.
        relief = (h["pos"] == "QB") & ~h["is_qb1"]
        for c in ("pass_yds", "pass_td", "cmp", "att", "ints"):
            h.loc[relief | (h["pos"] != "QB"), c] = np.nan
        h["epa_db"] = (h["pass_epa"] / (h["att"] + h["sacked"].fillna(0))).where(h["att"] >= 8)
        F.add_count(h, u)
        for c in ("pass_yds", "pass_td", "cmp", "att", "ints", "rush_yds", "car", "rec_yds", "rec", "tgt", "td", "rec_long", "rush_long", "snap_pct", "tgt_share", "rz_opp", "cpoe", "epa_db"):
            F.add_level(h, u, c, k=3.0, spans=self.spans)
        for c in ("pass_yds", "pass_td", "cmp", "att", "ints", "rush_yds", "car", "rec_yds", "rec", "tgt", "td", "rec_long", "rush_long"):
            F.add_opponent(h, u, c, span=8, shrink=6, clip=(0.65, 1.5))
        for c, n in (("def_pass_epa", "opp_pass_epa"), ("def_rush_epa", "opp_rush_epa"), ("def_pressure", "opp_pressure")):
            F.add_team_level(h, u, p.team_hist, c, n, span=8, side="opp_id")
        for d in (h, u):
            d["touch_base"] = d["tgt_base"] + d["car_base"]
        F.add_team_level(h, u, p.team_hist, "pass_rate", "own_pass_rate", span=8)
        F.add_team_level(h, u, p.team_hist, "plays", "own_plays", span=8)
        self.means = {c: float(h[c].mean()) for c in ("opp_pass_epa", "opp_rush_epa", "opp_pressure", "own_pass_rate", "own_plays", "implied")}
        # Quality of the quarterback who will throw the passes
        qb = h[h["is_qb1"]].set_index(["game_id", "team_id"])["epa_db_e10"]
        avg = float(qb.mean())
        h["qb_q"] = qb[~qb.index.duplicated()].reindex(pd.MultiIndex.from_frame(h[["game_id", "team_id"]])).fillna(avg).to_numpy()
        live = u[u["is_qb1"]].drop_duplicates("team_id").set_index("team_id")["epa_db_e10"]
        u["qb_q"] = u["team_id"].map(live).fillna(avg)
        self.means["qb_q"] = avg
        pos = {"WR": "WR", "TE": "TE", "RB": "RB"}
        p.rotation = F.expected_rotation(h, u, "touch_base", window=5, must=set(u.loc[u["is_qb1"], "player_id"]))
        who = F.add_absences(h, u, p.rotation, "tgt_base", window=5, by=pos, prefix="vact", doubt=p.doubtful())
        p.absent = {"": ("targets", who), "car": ("carries", F.add_absences(h, u, p.rotation, "car_base", window=5, prefix="vacc", doubt=p.doubtful()))}
        for d in (h, u):
            d["vact_pos"] = np.select([d["pos"] == k for k in pos], [d[f"vact_{k}"] for k in pos], 0.0)

    def eligible(self, m, d):
        ok = super().eligible(m, d)
        if "QB" in (m.positions or []):
            ok &= (d["pos"] != "QB") | d["is_qb1"]
        return ok

    def market_features(self, m):
        k, b, M = m.key, f"{m.key}_base", self.means
        x = m.exposure
        f = [Feat(b, "form", b, True)] + [Feat(f"{k}_e{s}", "form", b, True) for s in self.spans]
        if x != k:
            f += [Feat(f"{x}_base", "role", f"{x}_base", True), Feat(f"{x}_e3", "role", f"{x}_base", True), Feat(f"{x}_e10", "role", f"{x}_base", True)]
        f += [Feat(f"{k}_opp", "opp", 1.0), Feat("implied", "env", M["implied"]), Feat("spread", "env"), Feat("home", "env", 0.5), Feat("bye", "env")]
        if k in ("pass_yds", "pass_td", "cmp", "att", "ints"):
            f += [Feat("cpoe_e10", "form", "cpoe_base"), Feat("epa_db_e10", "form", "epa_db_base"), Feat("opp_pass_epa", "opp", M["opp_pass_epa"]), Feat("opp_pressure", "opp", M["opp_pressure"]),
                  Feat("own_pass_rate", "env", M["own_pass_rate"]), Feat("vact", "team"), Feat("wind", "env", 6.0)]
        elif k in ("rec_yds", "rec", "tgt", "rec_long"):
            f += [Feat("snap_pct_e3", "role", "snap_pct_base"), Feat("tgt_share_e5", "role", "tgt_share_base"), Feat("vact", "team"), Feat("vact_pos", "team"), Feat("qb_q", "team", M["qb_q"]),
                  Feat("own_pass_rate", "env", M["own_pass_rate"]), Feat("opp_pass_epa", "opp", M["opp_pass_epa"])]
        elif k in ("rush_yds", "car", "rush_long"):
            f += [Feat("snap_pct_e3", "role", "snap_pct_base"), Feat("vacc", "team"), Feat("opp_rush_epa", "opp", M["opp_rush_epa"]), Feat("own_plays", "env", M["own_plays"])]
        else:
            f += [Feat("rz_opp_base", "role", "rz_opp_base", True), Feat("rz_opp_e5", "role", "rz_opp_base", True), Feat("vact", "team"), Feat("vacc", "team")]
        return f

    def extra_evidence(self, p, r, m, ph):
        out, M = [], self.means
        g = p.games[r.game_id]["meta"] or {}

        def add(label, value, detail, d=0.0, t=0.0):
            out.append(dict(label=label, value=value, detail=detail, tone="up" if d > t else "down" if d < -t else "flat"))
        if g.get("total"):
            add("Implied team total", f"{r.implied:.1f} pts", f"From a spread of {abs(r.spread):g} {'for' if r.spread >= 0 else 'against'} and a total of {g['total']:g}; used as a game-script input", r.implied - M["implied"], 1.5)
        if m.key in ("rush_yds", "car", "rush_long"):
            add("EPA per rush allowed by opponent", f"{r.opp_rush_epa:+.3f}", f"four-season average {M['opp_rush_epa']:+.3f}", r.opp_rush_epa - M["opp_rush_epa"], 0.03)
        else:
            add("EPA per dropback allowed by opponent", f"{r.opp_pass_epa:+.3f}", f"four-season average {M['opp_pass_epa']:+.3f}", r.opp_pass_epa - M["opp_pass_epa"], 0.04)
            add("Opponent pressure rate", f"{r.opp_pressure * 100:.1f}%", f"average {M['opp_pressure'] * 100:.1f}%", M["opp_pressure"] - r.opp_pressure, 0.02)
        if r.pos == "QB":
            add("CPOE, recent starts", f"{r.cpoe_e10:+.1f}", "completion percentage over expected", r.cpoe_e10, 1.0)
        else:
            add("Snap share, last 3", f"{r.snap_pct_e3 * 100:.0f}%", f"season blend {r.snap_pct_base * 100:.0f}%", r.snap_pct_e3 - r.snap_pct_base, 0.05)
            if m.key not in ("rush_yds", "car", "rush_long"):
                add("Target share, last 5", f"{r.tgt_share_e5 * 100:.0f}%", f"season blend {r.tgt_share_base * 100:.0f}%", r.tgt_share_e5 - r.tgt_share_base, 0.02)
                q = p.players.get(r.qb_id, {}).get("name")
                add("Expected quarterback", q or "Not announced", f"EPA per dropback {r.qb_q:+.3f} in recent starts", r.qb_q - M["qb_q"], 0.05)
        add("Red-zone chances per game", f"{r.rz_opp_e5:.1f}", f"last 5; season blend {r.rz_opp_base:.1f}", r.rz_opp_e5 - r.rz_opp_base, 0.4)
        if g.get("roof"):
            add("Setting", {"dome": "Dome", "closed": "Closed roof", "outdoors": "Outdoors", "open": "Open roof"}.get(g["roof"], g["roof"]), "Wind forecast is not in the source until game day" if g.get("wind") is None and g["roof"] == "outdoors" else "")
        return out

    def limitations(self, m):
        return ["This week's injury report may not be final. Official statuses are published from Wednesday to Friday.",
                "Individual cornerback coverage is not in this data. The matchup reflects what the defence allows to the position.",
                "NFL samples are small: one season is 17 games, so even a stable role leaves wide uncertainty."]
