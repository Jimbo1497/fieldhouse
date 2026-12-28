"""One schema for every sport. Sport-specific numbers live in JSON `stats`, described by each module's spec."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column as col

from .db import Base, utcnow


class League(Base):
    __tablename__ = "leagues"
    id: Mapped[str] = col(String(40), primary_key=True)  # e.g. "nba"
    sport: Mapped[str] = col(String(60))                 # e.g. "Basketball": many leagues may share one
    name: Mapped[str] = col(String(120))
    kind: Mapped[str] = col(String(20), default="builtin")  # builtin | custom
    enabled: Mapped[bool] = col(Boolean, default=True)
    config: Mapped[dict | None] = col(JSON)              # declarative definition for custom leagues
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(ForeignKey("leagues.id"), index=True)
    abbr: Mapped[str] = col(String(20))
    name: Mapped[str] = col(String(120))
    color: Mapped[str | None] = col(String(10))
    logo: Mapped[str | None] = col(String(300))
    meta: Mapped[dict | None] = col(JSON)


class Player(Base):
    __tablename__ = "players"
    id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(ForeignKey("leagues.id"), index=True)
    name: Mapped[str] = col(String(120), index=True)
    position: Mapped[str | None] = col(String(20))
    team_id: Mapped[str | None] = col(String(80), index=True)
    headshot: Mapped[str | None] = col(String(300))
    jersey: Mapped[str | None] = col(String(8))
    active: Mapped[bool] = col(Boolean, default=True)
    meta: Mapped[dict | None] = col(JSON)


class Game(Base):
    __tablename__ = "games"
    id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(ForeignKey("leagues.id"))
    season: Mapped[int] = col(Integer)
    season_type: Mapped[str] = col(String(10), default="REG")
    week: Mapped[int | None] = col(Integer)
    start_time: Mapped[datetime | None] = col(DateTime)
    game_date: Mapped[str] = col(String(10))  # calendar date in the league's display time zone
    home_id: Mapped[str] = col(String(80))
    away_id: Mapped[str] = col(String(80))
    home_score: Mapped[int | None] = col(Integer)
    away_score: Mapped[int | None] = col(Integer)
    status: Mapped[str] = col(String(16), default="scheduled")  # scheduled | live | final | postponed
    status_detail: Mapped[str | None] = col(String(60))
    venue: Mapped[str | None] = col(String(120))
    meta: Mapped[dict | None] = col(JSON)
    __table_args__ = (Index("ix_games_league_date", "league_id", "game_date"),)


class PlayerGame(Base):
    __tablename__ = "player_games"
    game_id: Mapped[str] = col(String(80), primary_key=True)
    player_id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(String(40))
    season: Mapped[int] = col(Integer)
    game_date: Mapped[str] = col(String(10))
    team_id: Mapped[str] = col(String(80))
    opp_id: Mapped[str] = col(String(80))
    is_home: Mapped[bool] = col(Boolean)
    started: Mapped[bool | None] = col(Boolean)
    played: Mapped[bool] = col(Boolean)
    position: Mapped[str | None] = col(String(20))
    note: Mapped[str | None] = col(String(120))
    stats: Mapped[dict] = col(JSON)
    __table_args__ = (Index("ix_pg_league_season", "league_id", "season"), Index("ix_pg_player", "player_id"))


class TeamGame(Base):
    __tablename__ = "team_games"
    game_id: Mapped[str] = col(String(80), primary_key=True)
    team_id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(String(40))
    season: Mapped[int] = col(Integer)
    game_date: Mapped[str] = col(String(10))
    opp_id: Mapped[str] = col(String(80))
    is_home: Mapped[bool] = col(Boolean)
    stats: Mapped[dict] = col(JSON)
    __table_args__ = (Index("ix_tg_league_season", "league_id", "season"),)


class Injury(Base):
    __tablename__ = "injuries"
    player_id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(String(40), index=True)
    team_id: Mapped[str | None] = col(String(80))
    status: Mapped[str] = col(String(40))         # as published
    availability: Mapped[str] = col(String(16))   # out | doubtful | questionable | probable | unknown
    injury: Mapped[str | None] = col(String(120))
    comment: Mapped[str | None] = col(Text)
    as_of: Mapped[str] = col(String(40))          # what the report covers, e.g. a date or "Week 16"
    expected_return: Mapped[str | None] = col(String(20))


class SourceSync(Base):
    """Provenance: every dataset pull, good or bad."""
    __tablename__ = "source_syncs"
    league_id: Mapped[str] = col(String(40), primary_key=True)
    dataset: Mapped[str] = col(String(80), primary_key=True)
    source: Mapped[str] = col(String(60))
    url: Mapped[str | None] = col(String(400))
    status: Mapped[str] = col(String(16))  # ok | unchanged | error | unavailable
    rows: Mapped[int] = col(Integer, default=0)
    message: Mapped[str | None] = col(Text)
    source_updated: Mapped[datetime | None] = col(DateTime)
    data_through: Mapped[str | None] = col(String(40))
    checked_at: Mapped[datetime] = col(DateTime, default=utcnow)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    league_id: Mapped[str] = col(String(40), index=True)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    trained_through: Mapped[str] = col(String(10))
    metrics: Mapped[dict] = col(JSON)
    active: Mapped[bool] = col(Boolean, default=True)


class Projection(Base):
    """Latest full projection for each player in an upcoming game. Replaced on each run."""
    __tablename__ = "projections"
    game_id: Mapped[str] = col(String(80), primary_key=True)
    player_id: Mapped[str] = col(String(80), primary_key=True)
    market: Mapped[str] = col(String(40), primary_key=True)
    league_id: Mapped[str] = col(String(40), index=True)
    team_id: Mapped[str] = col(String(80))
    mean: Mapped[float] = col(Float)
    payload: Mapped[dict] = col(JSON)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)


class GameProjection(Base):
    __tablename__ = "game_projections"
    game_id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(String(40), index=True)
    payload: Mapped[dict] = col(JSON)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)


class Prediction(Base):
    """Append-only. Database triggers reject UPDATE and DELETE."""
    __tablename__ = "predictions"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    league_id: Mapped[str] = col(String(40), index=True)
    game_id: Mapped[str] = col(String(80), index=True)
    player_id: Mapped[str] = col(String(80), index=True)
    team_id: Mapped[str] = col(String(80))
    opp_id: Mapped[str] = col(String(80))
    market: Mapped[str] = col(String(40))
    kind: Mapped[str] = col(String(10))   # edge | floor
    side: Mapped[str] = col(String(6))    # over | under
    line: Mapped[float] = col(Float)
    projection: Mapped[float] = col(Float)
    probability: Mapped[float] = col(Float)
    confidence: Mapped[int] = col(Integer)
    evidence: Mapped[dict] = col(JSON)    # frozen snapshot of every number the call used
    model_version: Mapped[int] = col(Integer)
    game_start: Mapped[datetime] = col(DateTime)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)


class PredictionEvent(Base):
    """Status changes are recorded beside a prediction, never inside it."""
    __tablename__ = "prediction_events"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    prediction_id: Mapped[int] = col(ForeignKey("predictions.id"), index=True)
    event: Mapped[str] = col(String(16))  # superseded | withdrawn
    reason: Mapped[str] = col(String(300))
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("prediction_id"),)


class Outcome(Base):
    __tablename__ = "outcomes"
    prediction_id: Mapped[int] = col(ForeignKey("predictions.id"), primary_key=True)
    result: Mapped[str] = col(String(8))  # hit | miss | void
    actual: Mapped[float | None] = col(Float)
    note: Mapped[str | None] = col(String(200))
    settled_at: Mapped[datetime] = col(DateTime, default=utcnow)


class SavedPrediction(Base):
    __tablename__ = "saved_predictions"
    client_id: Mapped[str] = col(String(64), primary_key=True)
    prediction_id: Mapped[int] = col(ForeignKey("predictions.id"), primary_key=True)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)


class Narrative(Base):
    __tablename__ = "narratives"
    prediction_id: Mapped[int] = col(ForeignKey("predictions.id"), primary_key=True)
    text: Mapped[str] = col(Text)
    model: Mapped[str] = col(String(60))
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)


# ---------------------------------------------------------------- sportsbook odds

class OddsProvider(Base):
    """Settings and health of one licensed odds feed. The key is stored encrypted and never leaves the server."""
    __tablename__ = "odds_providers"
    id: Mapped[str] = col(String(40), primary_key=True)
    enabled: Mapped[bool] = col(Boolean, default=True)
    secret: Mapped[str | None] = col(Text)
    config: Mapped[dict] = col(JSON, default=dict)       # leagues, markets, poll_minutes, monthly_cap
    usage: Mapped[dict] = col(JSON, default=dict)        # what the provider says is used and left, and today's pacing
    report: Mapped[dict] = col(JSON, default=dict)       # last pull per league: games, lines, names not recognised
    status: Mapped[str] = col(String(16), default="new")  # new | ok | error
    error: Mapped[str | None] = col(Text)
    last_attempt: Mapped[datetime | None] = col(DateTime)
    last_success: Mapped[datetime | None] = col(DateTime)
    next_due: Mapped[datetime | None] = col(DateTime)


class OddsError(Base):
    __tablename__ = "odds_errors"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = col(String(40), index=True)
    league_id: Mapped[str | None] = col(String(40))
    message: Mapped[str] = col(Text)
    at: Mapped[datetime] = col(DateTime, default=utcnow)


class OddsPull(Base):
    """One refresh of one league at one feed: when, how long, what it cost and what came back. Old rows are trimmed."""
    __tablename__ = "odds_pulls"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = col(String(40), index=True)
    league_id: Mapped[str] = col(String(40))
    at: Mapped[datetime] = col(DateTime, default=utcnow)
    ms: Mapped[int] = col(Integer, default=0)
    ok: Mapped[bool] = col(Boolean, default=True)
    games: Mapped[int] = col(Integer, default=0)
    lines: Mapped[int] = col(Integer, default=0)
    changes: Mapped[int] = col(Integer, default=0)
    cost: Mapped[int] = col(Integer, default=0)
    message: Mapped[str | None] = col(Text)


class OddsLadder(Base):
    """Every line a book offers for one prop when it has more than the main one, as last seen. Same key as odds_current."""
    __tablename__ = "odds_ladders"
    key: Mapped[str] = col(String(24), primary_key=True)
    lines: Mapped[list] = col(JSON)                      # [[line, over, under], ...]
    seen_at: Mapped[datetime] = col(DateTime)


class Sportsbook(Base):
    __tablename__ = "sportsbooks"
    id: Mapped[str] = col(String(60), primary_key=True)
    name: Mapped[str] = col(String(80))
    enabled: Mapped[bool] = col(Boolean, default=True)
    known: Mapped[bool] = col(Boolean, default=True)     # False: a feed offered it, but there is no module for it yet
    last_seen: Mapped[datetime | None] = col(DateTime)


class OddsEvent(Base):
    """A game as the feed names it, and the game in our own schedule it was matched to."""
    __tablename__ = "odds_events"
    provider: Mapped[str] = col(String(40), primary_key=True)
    event_id: Mapped[str] = col(String(80), primary_key=True)
    league_id: Mapped[str] = col(String(40), index=True)
    home: Mapped[str] = col(String(120))
    away: Mapped[str] = col(String(120))
    start_time: Mapped[datetime] = col(DateTime)
    game_id: Mapped[str | None] = col(String(80))
    checked_at: Mapped[datetime] = col(DateTime)


class OddsCurrent(Base):
    """Latest state of one player line at one sportsbook. After the game starts it stays as the closing state."""
    __tablename__ = "odds_current"
    key: Mapped[str] = col(String(24), primary_key=True)
    prop_id: Mapped[str] = col(String(24), index=True)
    provider: Mapped[str] = col(String(40))
    book: Mapped[str] = col(String(60))
    league_id: Mapped[str] = col(String(40))
    event_id: Mapped[str] = col(String(80))
    game_id: Mapped[str | None] = col(String(80))
    player_id: Mapped[str | None] = col(String(80), index=True)
    player_name: Mapped[str] = col(String(120))
    market: Mapped[str] = col(String(40))
    start_time: Mapped[datetime] = col(DateTime, index=True)
    line: Mapped[float] = col(Float)
    over: Mapped[int | None] = col(Integer)              # American odds
    under: Mapped[int | None] = col(Integer)
    available: Mapped[bool] = col(Boolean)
    open_line: Mapped[float] = col(Float)
    open_over: Mapped[int | None] = col(Integer)
    open_under: Mapped[int | None] = col(Integer)
    open_at: Mapped[datetime | None] = col(DateTime)
    open_source: Mapped[str] = col(String(12))           # provider | first_seen
    book_updated_at: Mapped[datetime | None] = col(DateTime)  # the time stamp the feed gives
    seen_at: Mapped[datetime] = col(DateTime)            # when the feed last confirmed this line to us
    changed_at: Mapped[datetime] = col(DateTime)
    line_moves: Mapped[int] = col(Integer, default=0)
    price_moves: Mapped[int] = col(Integer, default=0)


class OddsQuote(Base):
    """Every change ever recorded. Rows are only added; the database refuses edits and deletes."""
    __tablename__ = "odds_quotes"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = col(String(24), index=True)
    provider: Mapped[str] = col(String(40))
    book: Mapped[str] = col(String(60))
    league_id: Mapped[str] = col(String(40))
    event_id: Mapped[str] = col(String(80))
    player_name: Mapped[str] = col(String(120))
    market: Mapped[str] = col(String(40))
    change: Mapped[str] = col(String(12))                # first | line | price | removed | returned
    line: Mapped[float] = col(Float)
    over: Mapped[int | None] = col(Integer)
    under: Mapped[int | None] = col(Integer)
    available: Mapped[bool] = col(Boolean)
    book_updated_at: Mapped[datetime | None] = col(DateTime)
    recorded_at: Mapped[datetime] = col(DateTime, default=utcnow)


class ProjectionLog(Base):
    """Our estimate next to the sportsbooks' line each time either moved. Rows are only added."""
    __tablename__ = "projection_log"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    prop_id: Mapped[str] = col(String(24), index=True)
    league_id: Mapped[str] = col(String(40))
    projection: Mapped[float] = col(Float)
    line: Mapped[float] = col(Float)
    p_over: Mapped[float] = col(Float)
    fair_over: Mapped[float | None] = col(Float)
    model_version: Mapped[int | None] = col(Integer)
    recorded_at: Mapped[datetime] = col(DateTime, default=utcnow)


class PropRecord(Base):
    """Frozen before the game: our projection, the sportsbook's line and its price.

    tracked: every prop we could compare, at first sight, at the middle of the market. Used to judge the model fairly.
    pick: a prop when it first qualified as an opportunity, at the price shown.
    """
    __tablename__ = "prop_records"
    id: Mapped[int] = col(Integer, primary_key=True, autoincrement=True)
    stage: Mapped[str] = col(String(8))
    prop_id: Mapped[str] = col(String(24), index=True)
    quote_key: Mapped[str] = col(String(24))
    league_id: Mapped[str] = col(String(40), index=True)
    game_id: Mapped[str] = col(String(80), index=True)
    player_id: Mapped[str] = col(String(80))
    market: Mapped[str] = col(String(40))
    book: Mapped[str] = col(String(60))
    provider: Mapped[str] = col(String(40))
    side: Mapped[str] = col(String(5))
    line: Mapped[float] = col(Float)
    price: Mapped[int] = col(Integer)
    projection: Mapped[float] = col(Float)
    p_model: Mapped[float] = col(Float)
    p_push: Mapped[float] = col(Float, default=0.0)
    p_fair: Mapped[float | None] = col(Float)
    p_implied: Mapped[float] = col(Float)
    ev: Mapped[float | None] = col(Float)
    score: Mapped[int | None] = col(Integer)
    confidence: Mapped[int | None] = col(Integer)
    model_version: Mapped[int | None] = col(Integer)
    evidence: Mapped[dict] = col(JSON)
    game_start: Mapped[datetime] = col(DateTime)
    created_at: Mapped[datetime] = col(DateTime, default=utcnow)
    __table_args__ = (Index("ux_prop_record", "stage", "prop_id", unique=True),)


class PropResult(Base):
    """What happened, and the last line seen before the start. Written once."""
    __tablename__ = "prop_results"
    record_id: Mapped[int] = col(Integer, primary_key=True, autoincrement=False)
    result: Mapped[str] = col(String(5))                 # win | loss | push | void
    actual: Mapped[float | None] = col(Float)
    close_line: Mapped[float | None] = col(Float)        # null: no line confirmed within an hour of the start
    close_over: Mapped[int | None] = col(Integer)
    close_under: Mapped[int | None] = col(Integer)
    close_seen_at: Mapped[datetime | None] = col(DateTime)
    close_prob: Mapped[float | None] = col(Float)        # margin-free chance of our side at the close, same line only
    clv: Mapped[float | None] = col(Float)               # value of our price against that chance
    beat_close: Mapped[bool | None] = col(Boolean)
    graded_at: Mapped[datetime] = col(DateTime, default=utcnow)
