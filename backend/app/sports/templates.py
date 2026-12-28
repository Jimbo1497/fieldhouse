"""Starting points for the "Add a Sport" screen.

`verified` templates have a public data source this project has loaded successfully. The rest carry sensible statistics and
prediction categories but no data connection, and say what to connect. None of them contains any numbers.
"""
SDV = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"


def st(key, label, short, column=None, **k):
    return dict(key=key, label=label, short=short, column=column or key, **k)


def mk(key, label, unit, avg, miles, pos=None):
    return dict(key=key, label=label, unit=unit, min_average=avg, milestones=miles, positions=pos)


HOOP = dict(
    exposure="min",
    player_stats=[st("min", "Minutes", "MIN", "minutes"), st("pts", "Points", "PTS", "points"), st("reb", "Rebounds", "REB", "rebounds"), st("ast", "Assists", "AST", "assists"),
                  st("tpm", "Three-pointers made", "3PM", "three_point_field_goals_made"), st("stl", "Steals", "STL", "steals"), st("blk", "Blocks", "BLK", "blocks"),
                  st("tov", "Turnovers", "TOV", "turnovers", higher_better=False), st("fga", "Field goal attempts", "FGA", "field_goals_attempted"),
                  st("fgm", "Field goals made", "FGM", "field_goals_made"), st("fta", "Free throw attempts", "FTA", "free_throws_attempted")],
    team_stats=["reb", "ast", "tpm", "tov"],
    advanced=[dict(key="ts", label="True shooting", short="TS%", formula="pts / (2 * (fga + 0.44 * fta))", percent=True, decimals=1),
              dict(key="efg", label="Effective field goal", short="eFG%", formula="(fgm + 0.5 * tpm) / fga", percent=True, decimals=1)],
    markets=[mk("pts", "Points", "points", 7, [5, 8, 10, 12, 15, 18, 20, 25]), mk("reb", "Rebounds", "rebounds", 3, [2, 3, 4, 5, 6, 8, 10]),
             mk("ast", "Assists", "assists", 2, [2, 3, 4, 5, 6, 8]), mk("tpm", "Three-pointers", "threes", 1, [1, 2, 3, 4])],
    position_groups={"PG": "G", "SG": "G", "SF": "F", "PF": "F"}, position_labels={"G": "guards", "F": "forwards", "C": "centers"})


def hoop_conn(tag, sch):
    return dict(type="table", source_name="sportsdataverse (ESPN)", schedule_url=f"{SDV}/espn_{tag}_schedules/{sch}_schedule_{{season}}.parquet",
                player_url=f"{SDV}/espn_{tag}_player_boxscores/player_box_{{season}}.parquet", injuries_url="",
                schedule_map=dict(game_id="id", date="date", home="home_id", away="away_id", home_score="home_score", away_score="away_score", home_name="home_display_name",
                                  away_name="away_display_name", home_abbr="home_abbreviation", away_abbr="away_abbreviation", home_logo="home_logo", away_logo="away_logo", status="status_type_name", venue="venue_full_name"),
                player_map=dict(game_id="game_id", player_id="athlete_id", player_name="athlete_display_name", team="team_id", position="athlete_position_abbreviation"), final_values=["STATUS_FINAL"])


NHL = dict(
    exposure="toi",
    player_stats=[st("toi", "Time on ice", "TOI", "toi", parse="clock"), st("goals", "Goals", "G"), st("assists", "Assists", "A"), st("points", "Points", "P"),
                  st("sog", "Shots on goal", "SOG", "shots_on_goal"), st("hits", "Hits", "HIT"), st("blocks", "Blocked shots", "BLK", "blocked_shots"),
                  st("ppg", "Power-play goals", "PPG", "power_play_goals"), st("saves", "Saves", "SV"), st("sa", "Shots against", "SA", "shots_against"), st("ga", "Goals against", "GA", "goals_against", higher_better=False)],
    team_stats=["sog", "hits", "blocks"],
    advanced=[dict(key="sh_pct", label="Shooting percentage", short="SH%", formula="goals / sog", percent=True, decimals=1),
              dict(key="sog60", label="Shots per 60 minutes", short="SOG/60", formula="60 * sog / toi", decimals=1), dict(key="sv_pct", label="Save percentage", short="SV%", formula="saves / sa", percent=True, decimals=1)],
    markets=[mk("sog", "Shots on goal", "shots", 1.5, [1, 2, 3, 4, 5], ["F", "D"]), mk("points", "Points", "points", 0.5, [1, 2, 3], ["F", "D"]), mk("goals", "Goals", "goals", 0.3, [1, 2], ["F", "D"]),
             mk("assists", "Assists", "assists", 0.35, [1, 2], ["F", "D"]), mk("hits", "Hits", "hits", 1.2, [1, 2, 3, 4], ["F", "D"]), mk("blocks", "Blocked shots", "blocks", 1.0, [1, 2, 3], ["F", "D"])],  # no saves: the starting goalie is not published in advance by this source
    blank_position="G",
    position_groups={"C": "F", "L": "F", "R": "F"}, position_labels={"F": "forwards", "D": "defensemen", "G": "goaltenders"})


def T(id, sport, name, body, *, verified=False, conn=None, needs="", season=2027, **k):
    return dict(id=id, sport=sport, name=name, verified=verified, needs=needs,
                config=dict(id=id, sport=sport, name=name, connector=conn or dict(type="none"), current_season=season, history_seasons=k.pop("history", 3), **{**body, **k}))


def simple(exposure, stats, markets, adv=(), team=(), **k):
    return dict(exposure=exposure, player_stats=stats, markets=markets, advanced=list(adv), team_stats=list(team), **k)


SOCCER = simple("min", [st("min", "Minutes", "MIN", "minutes"), st("goals", "Goals", "G"), st("assists", "Assists", "A"), st("shots", "Shots", "SH"), st("sot", "Shots on target", "SOT", "shots_on_target"),
                        st("passes", "Passes completed", "PAS", "passes_completed"), st("tackles", "Tackles", "TKL"), st("saves", "Saves", "SV"), st("xg", "Expected goals", "xG", decimals=2)],
                [mk("shots", "Shots", "shots", 1, [1, 2, 3, 4]), mk("sot", "Shots on target", "shots on target", 0.5, [1, 2, 3]), mk("goals", "Goals", "goals", 0.25, [1, 2]), mk("assists", "Assists", "assists", 0.2, [1]),
                 mk("tackles", "Tackles", "tackles", 1, [1, 2, 3, 4]), mk("saves", "Saves", "saves", 1.5, [2, 3, 4, 5], ["GK"])],
                [dict(key="shots90", label="Shots per 90 minutes", short="SH/90", formula="90 * shots / min", decimals=2)], ["shots", "sot"], horizon_days=7, position_labels={"GK": "goalkeepers", "D": "defenders", "M": "midfielders", "F": "forwards"})
PAID = "Needs a data provider with match-level player statistics. Options include API-Football, Sportmonks and Sportradar; most need a paid key."
SHORT = dict(min_games=5)

TEMPLATES = [
    T("wnba", "Basketball", "WNBA", HOOP, verified=True, conn=hoop_conn("wnba", "wnba"), season=2026),
    T("ncaam", "Basketball", "Men's College Basketball", HOOP, verified=True, conn=hoop_conn("mens_college_basketball", "mbb"), history=2, season_spans=True),
    T("ncaaw", "Basketball", "Women's College Basketball", HOOP, verified=True, conn=hoop_conn("womens_college_basketball", "wbb"), history=2, season_spans=True),
    T("nhl", "Hockey", "NHL", NHL, verified=True, season_spans=True, conn=dict(
        type="table", source_name="sportsdataverse (NHL)", schedule_url=f"{SDV}/nhl_schedules/nhl_schedule_{{season}}.parquet", player_url=f"{SDV}/nhl_player_boxscores/player_box_{{season}}.parquet", injuries_url="",
        schedule_map=dict(game_id="game_id", date="game_time", home="home_team_abbr", away="away_team_abbr", home_score="home_score", away_score="away_score", home_name="home_team_name", away_name="away_team_name", status="game_state", venue="venue"),
        player_map=dict(game_id="game_id", player_id="player_id", player_name="player_name", team="team_abbrev", position="position"), final_values=["OFF", "FINAL"])),
    T("mlb", "Baseball", "MLB", simple("pa", [st("pa", "Plate appearances / batters faced", "PA"), st("hits", "Hits", "H"), st("hr", "Home runs", "HR", "home_runs"), st("rbi", "Runs batted in", "RBI"), st("runs", "Runs", "R"), st("tb", "Total bases", "TB", "total_bases"),
                                              st("so_p", "Strikeouts (pitcher)", "K", "pitcher_strikeouts"), st("er", "Earned runs", "ER", "earned_runs", higher_better=False), st("outs", "Outs recorded", "OUTS", "outs_recorded")],
                                       [mk("hits", "Hits", "hits", 0.6, [1, 2]), mk("tb", "Total bases", "bases", 1, [1, 2, 3]), mk("hr", "Home runs", "home runs", 0.12, [1]), mk("so_p", "Strikeouts", "strikeouts", 3, [3, 4, 5, 6, 7, 8], ["P"]), mk("er", "Earned runs", "earned runs", 1.5, [1, 2, 3], ["P"])],
                                       position_labels={"P": "pitchers"}), needs="Needs player game logs. MLB's own Stats API (statsapi.mlb.com) is free for non-commercial use; export it to a table with one row per player per game.", season=2026),
    T("epl", "Soccer", "Premier League", SOCCER, needs=PAID), T("mls", "Soccer", "MLS", SOCCER, needs=PAID, season=2026), T("ucl", "Soccer", "Champions League", SOCCER, needs=PAID),
    T("ncaaf", "Football", "College Football", simple("plays", [st("plays", "Offensive plays", "PLAYS"), st("pass_yds", "Passing yards", "PASS", "passing_yards"), st("rush_yds", "Rushing yards", "RUSH", "rushing_yards"), st("rec_yds", "Receiving yards", "REC YDS", "receiving_yards"), st("rec", "Receptions", "REC", "receptions"), st("td", "Touchdowns", "TD", "touchdowns")],
                                                      [mk("pass_yds", "Passing yards", "yards", 120, [150, 200, 225, 250, 300], ["QB"]), mk("rush_yds", "Rushing yards", "yards", 25, [25, 50, 75, 100], ["RB", "QB"]), mk("rec_yds", "Receiving yards", "yards", 20, [25, 40, 50, 75], ["WR", "TE", "RB"]), mk("rec", "Receptions", "receptions", 2, [2, 3, 4, 5, 6], ["WR", "TE", "RB"])], horizon_days=7),
      needs="Needs a CollegeFootballData.com API key (free tier available) exported to tables.", season=2026, **SHORT),
    T("atp", "Tennis", "ATP Tour", simple("games", [st("games", "Games played", "GMS"), st("aces", "Aces", "ACE"), st("df", "Double faults", "DF", "double_faults", higher_better=False), st("games_won", "Games won", "GW")],
                                         [mk("aces", "Aces", "aces", 2, [3, 5, 8, 10, 12]), mk("games_won", "Games won", "games", 6, [8, 10, 12, 15])], adjust_absences=False, horizon_days=3), needs="Needs match-level statistics. Set each player as both the player and the team, so opponents work as matchups. Providers: Sportradar, API-Tennis."),
    T("pga", "Golf", "PGA Tour", simple("holes", [st("holes", "Holes played", "HOLES"), st("birdies", "Birdies", "BIR"), st("bogeys", "Bogeys", "BOG", higher_better=False), st("gir", "Greens in regulation", "GIR")],
                                       [mk("birdies", "Birdies", "birdies", 8, [8, 10, 12, 15, 18]), mk("gir", "Greens in regulation", "greens", 25, [30, 35, 40, 45, 50])], event_format="field", adjust_opponent=False, adjust_absences=False, horizon_days=7), needs="Needs tournament-level player results. Providers: DataGolf (paid), SportsDataIO.", **SHORT),
    T("ufc", "MMA", "UFC", simple("min", [st("min", "Fight minutes", "MIN", "minutes"), st("sig", "Significant strikes", "SIG", "significant_strikes"), st("td", "Takedowns", "TD", "takedowns"), st("kd", "Knockdowns", "KD", "knockdowns")],
                                 [mk("sig", "Significant strikes", "strikes", 15, [20, 30, 40, 50, 75, 100]), mk("td", "Takedowns", "takedowns", 0.8, [1, 2, 3])], adjust_absences=False, horizon_days=14, min_games=3), needs="Needs fight-level statistics. Set each fighter as both the player and the team. Fighters compete rarely, so samples stay small.", season=2026),
    T("boxing", "Boxing", "Boxing", simple("rounds", [st("rounds", "Rounds", "RDS"), st("landed", "Punches landed", "PL", "punches_landed"), st("thrown", "Punches thrown", "PT", "punches_thrown")],
                                          [mk("landed", "Punches landed", "punches", 40, [50, 75, 100, 125, 150])], [dict(key="acc", label="Punch accuracy", short="ACC%", formula="landed / thrown", percent=True, decimals=1)], adjust_absences=False, horizon_days=14, min_games=3), needs="Needs punch statistics such as CompuBox (licensed).", season=2026),
    T("nascar", "Motorsport", "NASCAR Cup Series", simple("laps", [st("laps", "Laps completed", "LAPS"), st("led", "Laps led", "LED", "laps_led"), st("fast", "Fastest laps", "FAST", "fastest_laps")],
                                                         [mk("led", "Laps led", "laps", 5, [1, 5, 10, 25, 50]), mk("fast", "Fastest laps", "laps", 4, [5, 10, 15, 20])], event_format="field", adjust_opponent=False, adjust_absences=False, horizon_days=7), needs="Needs race-level driver results exported to a table.", **SHORT),
    T("f1", "Motorsport", "Formula 1", simple("laps", [st("laps", "Laps completed", "LAPS"), st("points", "Championship points", "PTS"), st("gained", "Positions gained", "GAIN", "positions_gained")],
                                             [mk("points", "Championship points", "points", 1, [1, 4, 8, 12, 15, 18])], event_format="field", adjust_opponent=False, adjust_absences=False, horizon_days=7), needs="Race results are free from the Jolpica F1 API; export one row per driver per race.", season=2026, **SHORT),
    T("cricket", "Cricket", "Cricket (T20)", simple("balls", [st("balls", "Balls faced", "BF", "balls_faced"), st("runs", "Runs", "R"), st("sixes", "Sixes", "6s"), st("wkts", "Wickets", "W", "wickets")],
                                                   [mk("runs", "Runs", "runs", 12, [10, 15, 20, 25, 30, 40, 50]), mk("sixes", "Sixes", "sixes", 0.6, [1, 2, 3])], [dict(key="sr", label="Strike rate", short="SR", formula="100 * runs / balls", decimals=1)]), needs="Ball-by-ball files are free from Cricsheet; export innings totals to a table.", season=2026),
    T("rugby", "Rugby", "Rugby Union", simple("min", [st("min", "Minutes", "MIN", "minutes"), st("tackles", "Tackles", "TKL"), st("carries", "Carries", "CAR"), st("metres", "Metres gained", "M"), st("tries", "Tries", "T")],
                                             [mk("tackles", "Tackles", "tackles", 4, [5, 8, 10, 12, 15]), mk("carries", "Carries", "carries", 4, [5, 8, 10, 12]), mk("metres", "Metres gained", "metres", 20, [25, 40, 60, 80])], horizon_days=7), needs=PAID, **SHORT),
    T("volleyball", "Volleyball", "Volleyball", simple("sets", [st("sets", "Sets played", "SETS"), st("kills", "Kills", "K"), st("digs", "Digs", "DIG"), st("aces", "Service aces", "SA"), st("blocks", "Blocks", "BLK")],
                                                      [mk("kills", "Kills", "kills", 5, [5, 8, 10, 12, 15]), mk("digs", "Digs", "digs", 4, [5, 8, 10, 12, 15])]), needs="Needs match-level player box scores exported to a table."),
]
