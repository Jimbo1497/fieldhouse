"""What each sport's player markets are called, here and at each provider. A new sport is a new list; nothing else changes.

`key` equals the statistic the app projects, so a line finds its projection by name. Markets without one still compare books.
`words` must all appear in the feed's own market title where the id alone is not proof of meaning.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PropMarket:
    key: str
    label: str
    unit: str
    toa: str | None = None    # The Odds API market key
    sgo: str | None = None    # SportsGameOdds statID
    words: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class OddsLeague:
    id: str
    name: str
    sport: str
    toa: str | None = None
    sgo: str | None = None
    horizon_days: int = 2
    markets: tuple[PropMarket, ...] = field(default=())

    def market(self, key):
        return next((m for m in self.markets if m.key == key), None)


M = PropMarket
HOOPS = (
    M("pts", "Points", "points", "player_points", "points"),
    M("reb", "Rebounds", "rebounds", "player_rebounds", "rebounds", ("rebounds",)),
    M("ast", "Assists", "assists", "player_assists", "assists"),
    M("pr", "Pts + Reb", "points and rebounds combined", "player_points_rebounds", "points+rebounds"),
    M("pa", "Pts + Ast", "points and assists combined", "player_points_assists", "points+assists"),
    M("ra", "Reb + Ast", "rebounds and assists combined", "player_rebounds_assists", "rebounds+assists"),
    M("pra", "Pts + Reb + Ast", "points, rebounds and assists combined", "player_points_rebounds_assists", "points+rebounds+assists"),
    M("tpm", "Three-pointers", "threes", "player_threes", "threePointersMade"),
    M("stl", "Steals", "steals", "player_steals", "steals", ("steals",)),
    M("blk", "Blocks", "blocks", "player_blocks", "blocks", ("blocks",)),
    M("tov", "Turnovers", "turnovers", "player_turnovers", "turnovers", ("turnovers",)),
)
TD = "Most books also count a return or defensive touchdown. The projection covers rushing and receiving only."
FOOTBALL = (
    M("pass_yds", "Passing yards", "yards", "player_pass_yds", "passing_yards"),
    M("pass_td", "Passing touchdowns", "touchdowns", "player_pass_tds", "passing_touchdowns"),
    M("cmp", "Completions", "completions", "player_pass_completions", "passing_completions", ("completions",)),
    M("att", "Pass attempts", "attempts", "player_pass_attempts", "passing_attempts", ("attempts",)),
    M("ints", "Interceptions", "interceptions", "player_pass_interceptions", "passing_interceptions", ("interceptions",)),
    M("rush_yds", "Rushing yards", "yards", "player_rush_yds", "rushing_yards", ("rush", "yards")),
    M("car", "Rushing attempts", "carries", "player_rush_attempts", "rushing_attempts", ("rush", "attempts")),
    M("rec_yds", "Receiving yards", "yards", "player_reception_yds", "receiving_yards", ("receiving", "yards")),
    M("rec", "Receptions", "receptions", "player_receptions", "receiving_receptions", ("receptions",)),
    M("tgt", "Targets", "targets", None, "receiving_targets", ("targets",)),
    M("td", "Anytime touchdown", "touchdowns", "player_anytime_td", "touchdowns", (), TD),
    M("rec_long", "Longest reception", "yards", "player_reception_longest", "receiving_longestReception"),
    M("rush_long", "Longest rush", "yards", "player_rush_longest", "rushing_longestRush", ("longest", "rush")),
)
HOCKEY = (
    M("sog", "Shots on goal", "shots", "player_shots_on_goal", "shots_onGoal", ("shots",)),
    M("goals", "Goals", "goals", "player_goals", "goals", ("goals",)),
    M("assists", "Assists", "assists", "player_assists", "assists", ("assists",)),
    M("points", "Points", "points", "player_points", "goals+assists", ("points",)),
    M("blocks", "Blocked shots", "blocks", "player_blocked_shots", "blocks", ("block",)),
    M("saves", "Goaltender saves", "saves", "player_total_saves", "goalie_saves", ("saves",)),
)
BASEBALL = (
    M("hits", "Hits", "hits", "batter_hits", "batting_hits", ("hits",)),
    M("tb", "Total bases", "bases", "batter_total_bases", "batting_totalBases", ("bases",)),
    M("hr", "Home runs", "home runs", "batter_home_runs", "batting_homeRuns", ("home", "runs")),
    M("rbi", "Runs batted in", "RBI", "batter_rbis", "batting_RBI", ("rbi",)),
    M("runs", "Runs", "runs", "batter_runs_scored", None),
    M("so_p", "Pitcher strikeouts", "strikeouts", "pitcher_strikeouts", "pitching_strikeouts", ("strikeouts",)),
    M("outs", "Pitcher outs", "outs", "pitcher_outs", "pitching_outs", ("outs",)),
    M("er", "Earned runs allowed", "earned runs", "pitcher_earned_runs", "pitching_earnedRuns", ("earned",)),
)
SOCCER = (
    M("goals", "Goals", "goals", "player_goal_scorer_anytime", "goals", ("goal",)),
    M("assists", "Assists", "assists", "player_assists", "assists", ("assist",)),
    M("shots", "Shots", "shots", "player_shots", "shots", ("shots",)),
    M("sot", "Shots on target", "shots on target", "player_shots_on_target", "shots_onGoal"),
)
TENNIS = (
    M("aces", "Aces", "aces", None, "aces", ("aces",)),
    M("df", "Double faults", "double faults", None, "doubleFaults", ("double", "faults")),
    M("games_won", "Games won", "games", None, "games", ("games",)),
)
GOLF = (
    M("birdies", "Birdies", "birdies", None, "birdies", ("birdies",)),
    M("round_score", "Round score", "strokes", None, "strokes", ("strokes",)),
    M("finish", "Finishing position", "place", None, "finishPosition", ("finish",)),
)
L = OddsLeague
LEAGUES: dict[str, OddsLeague] = {x.id: x for x in (
    L("nba", "NBA", "Basketball", "basketball_nba", "NBA", 2, HOOPS),
    L("nfl", "NFL", "Football", "americanfootball_nfl", "NFL", 7, FOOTBALL),
    L("nhl", "NHL", "Hockey", "icehockey_nhl", "NHL", 2, HOCKEY),
    L("wnba", "WNBA", "Basketball", "basketball_wnba", "WNBA", 2, HOOPS),
    L("ncaam", "Men's College Basketball", "Basketball", "basketball_ncaab", "NCAAB", 1, HOOPS),
    L("ncaaf", "College Football", "Football", "americanfootball_ncaaf", "NCAAF", 7, FOOTBALL),
    L("mlb", "MLB", "Baseball", "baseball_mlb", "MLB", 2, BASEBALL),
    L("epl", "Premier League", "Soccer", "soccer_epl", "EPL", 4, SOCCER),
    L("mls", "MLS", "Soccer", "soccer_usa_mls", "MLS", 4, SOCCER),
    L("atp", "ATP Tour", "Tennis", None, "ATP", 2, TENNIS),
    L("pga", "PGA Tour", "Golf", None, "PGA_MEN", 5, GOLF),
)}


def register(league: OddsLeague):
    """Lets a new sport add its own markets from its module."""
    LEAGUES[league.id] = league


def resolve(lid: str, field_: str, name: str, title: str | None = None) -> PropMarket | None:
    """Provider name -> our market, or None when we cannot be sure what it means."""
    lg = LEAGUES.get(lid)
    m = next((m for m in lg.markets if getattr(m, field_) == name), None) if lg else None
    if m and title is not None and any(w not in title.lower() for w in m.words):
        return None
    return m
