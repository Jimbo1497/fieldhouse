"""Licensed and open odds feeds. To add one, write a Provider subclass and list it here."""
from .kalshi import Kalshi
from .parlayapi import ParlayAPI
from .propline import PropLine
from .sportsgameodds import SportsGameOdds
from .the_odds_api import TheOddsAPI
from .therundown import TheRundown

PROVIDERS = {p.id: p for p in (Kalshi(), PropLine(), TheOddsAPI(), SportsGameOdds(), ParlayAPI(), TheRundown())}

# Looked into and left out, with the reason. Shown in Settings so nobody has to repeat the search.
NOT_CONNECTED = (
    ("DraftKings, FanDuel, BetMGM, Caesars, theScore Bet, bet365, Fanatics, BetRivers, Hard Rock Bet, Bovada, Underdog, PrizePicks", "None has an odds API open to the public. Their lines arrive through the feeds above; reading their sites directly would break their terms.", ""),
    ("Pinnacle's own API", "Closed to the public since 23 July 2025. Its lines are available through the feeds above.", "https://github.com/pinnacleapi/pinnacleapi-documentation"),
    ("OpticOdds", "Sold by contract only; no public price.", "https://opticodds.com/pricing"),
    ("Sportradar Odds Comparison", "Enterprise contract.", "https://developer.sportradar.com/odds/reference/intro"),
    ("SportsDataIO", "Enterprise contract for player lines.", "https://sportsdata.io"),
    ("odds-api.io", "Paid plans start at $65 a month. Not built because the feeds above already cover the major US sportsbooks.", "https://odds-api.io"),
)
