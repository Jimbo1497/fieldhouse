"""One module per sportsbook. To add one, copy a file in this folder and change the names: the app finds it on start.

A module says who the sportsbook is and what each licensed feed calls it: BOOK for one, ALL for several that belong together. None of these companies offers an open odds API
to the public, so their lines arrive through a feed. If you obtain a direct agreement with one, write a provider in
odds/providers for it and point the book's `ids` at that provider; the rest of the app needs no change.
"""
import importlib
import pkgutil
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Book:
    id: str
    name: str
    ids: dict[str, str] = field(default_factory=dict)  # provider id -> what that provider calls this sportsbook
    note: str = ""
    kind: str = "sportsbook"       # sportsbook | pickem (pays by entry, not by odds) | exchange (people trade with each other)
    offshore: bool = False         # not licensed by any US state
    rank: int = 50                 # lower is asked for first when a plan charges by the number of sportsbooks
    priced: tuple[str, ...] | None = None  # feeds whose odds for it are its own; None = all. Elsewhere only the line is kept.
    mark: str = ""                 # one to three letters shown beside the name

    def odds_from(self, provider: str) -> bool:
        return self.priced is None or provider in self.priced


BOOKS: dict[str, Book] = {}


def load():
    for m in pkgutil.iter_modules(__path__):
        x = importlib.import_module(f"{__name__}.{m.name}")
        for b in getattr(x, "ALL", None) or (x.BOOK,):
            BOOKS[b.id] = b


def of(provider: str, name: str) -> Book | None:
    return next((b for b in BOOKS.values() if b.ids.get(provider) == name), None)


load()
