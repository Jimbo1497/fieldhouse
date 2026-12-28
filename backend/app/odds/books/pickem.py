"""Pick'em apps. They publish a player line, but what you win depends on the whole entry, so most of their "odds" in the feeds
are placeholders. Those are thrown away and only the line is kept."""
from . import Book

LINE = "A pick'em app: it has a line but no odds of its own, because the payout depends on the whole entry."
ALL = (
    Book("prizepicks", "PrizePicks", {x: "prizepicks" for x in ("the_odds_api", "sportsgameodds", "propline", "parlayapi")}, LINE, "pickem", rank=12, priced=(), mark="PP"),
    Book("underdog", "Underdog Fantasy", {x: "underdog" for x in ("the_odds_api", "sportsgameodds", "propline", "parlayapi")},
         "A pick'em app. Odds are shown only where the feed carries Underdog's own price for one leg; the payout still depends on the whole entry.", "pickem", rank=11, priced=("propline",), mark="UD"),
    Book("sleeper", "Sleeper", {x: "sleeper" for x in ("sportsgameodds", "propline", "parlayapi")}, LINE, "pickem", rank=80, priced=(), mark="SLP"),
    Book("pick6", "DraftKings Pick6", {x: "pick6" for x in ("the_odds_api", "propline", "parlayapi")}, LINE, "pickem", rank=81, priced=(), mark="P6"),
    Book("parlayplay", "ParlayPlay", {x: "parlayplay" for x in ("the_odds_api", "sportsgameodds", "propline")}, LINE, "pickem", rank=82, priced=(), mark="PLY"),
    Book("dabble", "Dabble", {"the_odds_api": "dabble_us_dfs", "propline": "dabble"}, LINE, "pickem", rank=83, priced=(), mark="DAB"),
)
