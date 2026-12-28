"""Exchanges, where customers trade with each other. The price is the best offer at that moment and can be small."""
from . import Book

NOTE = "An exchange: the price is the best offer from another customer and may cover only a small stake."
ALL = (
    Book("kalshi", "Kalshi", {"kalshi": "kalshi"}, "A federally regulated exchange. Lines sit at round thresholds, and the odds shown include its trading fee.", "exchange", rank=90, mark="KAL"),
    Book("novig", "Novig", {"the_odds_api": "novig", "sportsgameodds": "novig", "propline": "novig", "parlayapi": "novig", "therundown": "30"}, NOTE, "exchange", rank=91, mark="NOV"),
    Book("prophetx", "ProphetX", {"the_odds_api": "prophetx", "sportsgameodds": "prophetexchange", "propline": "prophetx", "parlayapi": "prophetx", "therundown": "29"}, NOTE, "exchange", rank=92, mark="PX"),
    Book("polymarket", "Polymarket", {"the_odds_api": "polymarket", "sportsgameodds": "polymarket", "propline": "polymarket", "parlayapi": "polymarket", "therundown": "26"}, NOTE, "exchange", rank=93, mark="PM"),
    Book("sporttrade", "Sporttrade", {"sportsgameodds": "sporttrade"}, NOTE, "exchange", rank=94, mark="ST"),
)
