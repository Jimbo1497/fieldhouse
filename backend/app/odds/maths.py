"""Odds arithmetic. Everything is stored as American odds, the form US sportsbooks publish."""


def decimal(american: int) -> float:
    return 1 + (american / 100 if american > 0 else 100 / -american)


def american(dec: float) -> int:
    return round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))


def implied(price: int) -> float:
    """Chance at which this price breaks even. Still contains the bookmaker's margin."""
    return 1 / decimal(price)


def valid(price) -> int | None:
    """American odds are never between -100 and +100. Anything else is a feed error, not a price."""
    try:
        v = round(float(str(price).replace("+", "")))
    except (TypeError, ValueError):
        return None
    return v if 100 <= abs(v) <= 100000 else None


def fair(over: int | None, under: int | None) -> tuple[float, float] | None:
    """(margin-free chance of the over, margin). The margin is removed in proportion to each side's implied chance.
    Needs both sides: with one price the margin cannot be known."""
    if over is None or under is None:
        return None
    a, b = implied(over), implied(under)
    if a + b < 0.97:  # paying more than it takes on both sides is a broken quote
        return None
    return a / (a + b), a + b - 1


def ev(p_win: float, p_push: float, price: int) -> float:
    """Average return per unit staked, if p_win were exactly right."""
    return p_win * (decimal(price) - 1) - (1 - p_win - p_push)
