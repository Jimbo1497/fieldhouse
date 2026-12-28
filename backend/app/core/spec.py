"""What a sport must declare about itself. The engine, API and UI read only this, never a sport's name."""
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


class StatDef(BaseModel):
    key: str
    label: str
    short: str
    group: str = "Box score"
    decimals: int = 1
    percent: bool = False
    higher_better: bool = True
    # How to combine games: plain mean, mean weighted by another stat, or a formula over summed stats.
    agg: Literal["mean", "weighted", "formula"] = "mean"
    weight: str | None = None
    formula: str | None = None
    note: str | None = None

    @field_validator("key")
    @classmethod
    def _key(cls, v):
        if not KEY.match(v):
            raise ValueError("use lower-case letters, digits and _")
        return v


class MarketDef(BaseModel):
    """A statistical category the engine projects."""
    key: str                      # the stat predicted
    label: str
    unit: str
    exposure: str                 # the stat that measures opportunity (minutes, targets, ice time ...)
    min_average: float            # below this the category is noise for the player: no projection
    positions: list[str] | None = None
    milestones: list[float]       # thresholds worth quoting, e.g. 10, 15, 20 points
    step: float = 1.0
    over_only: bool = False       # rare events: "will not happen" is nearly always likely, so it is not a finding
    calls: bool = True            # False: projected, but never ranked as a prediction


class Capability(BaseModel):
    name: str
    status: Literal["live", "partial", "missing"]
    detail: str


class SportSpec(BaseModel):
    id: str
    sport: str
    name: str
    season_spans: bool = False    # season 2027 is shown as 2026-27
    exposure: str
    exposure_label: str
    windows: list[int] = [5, 10, 15, 20]
    stats: list[StatDef]
    team_stats: list[StatDef]
    markets: list[MarketDef]
    position_groups: dict[str, str] = Field(default_factory=dict)  # raw position -> matchup group
    position_labels: dict[str, str] = Field(default_factory=dict)
    capabilities: list[Capability] = Field(default_factory=list)
    horizon_days: int = 2
    min_games: int = 8
    headline: list[str] = Field(default_factory=list)       # stats on cards and tables
    team_headline: list[str] = Field(default_factory=list)
    model_note: str = ""

    def stat(self, key):
        return next((s for s in self.stats if s.key == key), None)

    def market(self, key):
        return next((m for m in self.markets if m.key == key), None)
