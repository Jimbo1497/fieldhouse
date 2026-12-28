"""What an odds feed must be able to do. Each provider is one file that subclasses Provider."""
import logging
import math
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from ..maths import decimal

log = logging.getLogger("fieldhouse.odds")


class ProviderError(Exception):
    """Message is safe to show: it never contains the request address, because one provider puts the key in it."""
    def __init__(self, msg, status=None, body="", retry_after=None):
        super().__init__(msg)
        self.status, self.body, self.retry_after = status, body, retry_after


@dataclass
class Event:
    id: str
    league: str
    home: str
    away: str
    start: datetime


@dataclass
class Quote:
    """One sportsbook's main line for one player. over/under are American odds; None means that side is not offered."""
    event_id: str
    book: str            # the provider's name for the sportsbook
    player: str
    market: str          # our key
    line: float
    over: int | None
    under: int | None
    available: bool = True
    updated_at: datetime | None = None
    open_line: float | None = None
    open_over: int | None = None
    open_under: int | None = None
    ladder: list[tuple] | None = None   # every line on offer as (line, over, under), when the feed has more than one


@dataclass
class Usage:
    used: int | None = None
    limit: int | None = None
    days: int | None = None  # how many days the allowance still has to last; None = until the month ends

    @property
    def left(self):
        return None if self.limit is None or self.used is None else max(0, self.limit - self.used)


@dataclass
class Pull:
    events: list[Event] = field(default_factory=list)      # games that were actually answered for
    quotes: list[Quote] = field(default_factory=list)
    offered: int = 0                                       # games the feed has in range
    unknown: dict[str, int] = field(default_factory=dict)  # market names we do not map, so mistakes are visible
    asked: set[str] | None = None                          # our market keys requested; None = everything
    cost: int = 0
    usage: Usage = field(default_factory=Usage)
    error: ProviderError | None = None                     # stopped part-way; what is above is still good


def _seconds(v) -> float | None:
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        return None


def number(v) -> float | None:
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def header_usage(r, used: str, left: str, days: int | None = None) -> Usage:
    a, b = number(r.headers.get(used)), number(r.headers.get(left))
    return Usage() if a is None or b is None else Usage(int(a), int(a + b), days)


def when(s) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0) if d.tzinfo else d.replace(microsecond=0)


def balanced(lines: dict[float, dict]) -> float | None:
    """The main line among several: both sides priced, and the two closest to each other."""
    def off(p):
        o, u = p.get("over"), p.get("under")
        return abs(1 / decimal(o) - 1 / decimal(u)) if o and u else 9
    return min(lines, key=lambda x: (off(lines[x]), x)) if lines else None


class Provider(ABC):
    id: str
    name: str
    env: str               # setting that may hold the key
    base: str
    unit: str              # what the plan counts
    signup: str
    needs: str             # what an admin has to obtain
    limits: str            # known restrictions, in plain words
    plans: tuple[tuple[str, str, str], ...] = ()  # (plan, price, what it allows), as published by the provider
    checked = ""           # when the plans above were read from the provider's site
    docs = ""
    covers = ""            # sportsbooks worth naming, in plain words
    keyless = False        # an open feed: nothing to buy, nothing to enter
    per = "game"           # what unit_cost buys: one "game", or one "refresh" of a whole league
    book_step: int | None = None  # set when asking for more sportsbooks costs more: how many one unit covers
    wait_limit = 0.0       # a 429 that clears within this many seconds is waited out instead of reported
    per_second = 2.0
    transport: httpx.BaseTransport | None = None  # tests replace the network here

    def __init__(self):
        self._next, self._lock = 0.0, threading.Lock()

    @abstractmethod
    def league(self, lid: str) -> str | None:
        """The feed's name for a league, or None when it has no player lines for it."""

    @abstractmethod
    def check(self, key: str) -> Usage:
        """Cheapest call that proves the key works."""

    @abstractmethod
    def unit_cost(self, markets: int, books: int) -> int:
        """What one game costs."""

    @abstractmethod
    def pull(self, key: str, lid: str, books: list[str], markets: list[str] | None, until: datetime, max_games: int) -> Pull:
        """Current pre-game player lines, soonest games first."""

    def get(self, path: str, params: dict | None = None, headers: dict | None = None) -> httpx.Response:
        for attempt in range(8 if self.wait_limit else 3):
            with self._lock:
                now = time.monotonic()
                at = max(now, self._next)
                self._next = at + 1 / self.per_second
            time.sleep(max(0, at - now))
            try:
                with httpx.Client(timeout=httpx.Timeout(30, connect=10), transport=self.transport) as c:
                    r = c.get(self.base + path, params=params, headers={"Accept": "application/json", **(headers or {})})
            except httpx.ProxyError:
                raise ProviderError(f"This server's network does not allow connections to {httpx.URL(self.base).host}")
            except httpx.HTTPError as e:
                if attempt >= 2:
                    raise ProviderError(f"Could not reach {self.name} ({type(e).__name__})")
                time.sleep(1.5 * 2 ** attempt)
                continue
            if r.status_code < 400:
                try:
                    r.json()
                except ValueError:
                    raise ProviderError(f"{self.name} sent a reply that could not be read")
                return r
            if r.status_code == 401:
                raise ProviderError(f"{self.name} rejected the API key", 401, r.text[:2000])
            if r.status_code == 403:
                raise ProviderError(f"{self.name} refused the request: the plan may not include it", 403, r.text[:2000])
            if r.status_code == 429:
                soon = _seconds(r.headers.get("x-ratelimit-reset"))
                if soon is None and self.wait_limit:
                    soon = 3.0
                if attempt < 7 and soon is not None and soon <= self.wait_limit:
                    with self._lock:
                        self._next = max(self._next, time.monotonic() + soon + 0.5 + 1.5 * attempt)  # others on the same address use the allowance too
                    continue
                ra = r.headers.get("retry-after", "")
                raise ProviderError(f"{self.name}: its request limit has been reached", 429, r.text[:2000], int(ra) if ra.isdigit() else None)
            if r.status_code < 500 or attempt >= 2:
                raise ProviderError(f"{self.name} answered with HTTP {r.status_code}", r.status_code, r.text[:2000])
            time.sleep(1.5 * 2 ** attempt)
        raise ProviderError(f"Could not reach {self.name}")
