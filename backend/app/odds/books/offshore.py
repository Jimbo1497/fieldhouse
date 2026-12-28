"""Sportsbooks that take US customers without a licence from any US state. Kept for comparison and marked as offshore."""
from . import Book

ALL = (
    Book("betonline", "BetOnline", {"the_odds_api": "betonlineag", "sportsgameodds": "betonline", "propline": "betonlineag", "therundown": "6"}, offshore=True, rank=70, mark="BOL"),
    Book("betus", "BetUS", {"the_odds_api": "betus", "sportsgameodds": "betus", "propline": "betus"}, offshore=True, rank=71, mark="BUS"),
    Book("lowvig", "LowVig", {"the_odds_api": "lowvig", "sportsgameodds": "lowvig", "propline": "lowvig", "therundown": "11"}, offshore=True, rank=72, mark="LOW"),
    Book("mybookie", "MyBookie", {"the_odds_api": "mybookieag", "sportsgameodds": "mybookie"}, offshore=True, rank=73, mark="MYB"),
)
