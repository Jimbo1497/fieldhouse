"""Smaller sportsbooks licensed in some US states, and social ones."""
from . import Book

ALL = (
    Book("ballybet", "Bally Bet", {"the_odds_api": "ballybet", "sportsgameodds": "ballybet", "propline": "ballybet"}, mark="BAL"),
    Book("betparx", "betPARX", {"the_odds_api": "betparx", "sportsgameodds": "betparx", "propline": "betparx", "parlayapi": "parx"}, mark="PRX"),
    Book("circa", "Circa Sports", {"the_odds_api": "circasports", "sportsgameodds": "circa", "propline": "circa", "therundown": "32"}, mark="CIR"),
    Book("unibet", "Unibet", {"sportsgameodds": "unibet", "propline": "unibet", "therundown": "21"}, "Prices come from its sites outside the United States.", mark="UNI"),
    Book("fliff", "Fliff", {"the_odds_api": "fliff", "sportsgameodds": "fliff", "propline": "fliff", "parlayapi": "fliff"}, "A social sportsbook that plays with its own coins.", rank=60, mark="FLF"),
    Book("rebet", "Rebet", {"the_odds_api": "rebet", "propline": "rebet"}, "A social sportsbook that plays with its own coins.", rank=61, mark="RBT"),
    Book("onyx", "Onyx Odds", {"propline": "onyx", "therundown": "38"}, "A social sportsbook that plays with its own coins.", rank=62, mark="ONX"),
)
