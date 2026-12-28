"""Finds sport modules. Built-in ones are Python classes; custom ones are rows in `leagues` with a validated config."""
import json
import logging
from pathlib import Path

from sqlalchemy import select

from ..config import settings
from ..db import session, upsert
from ..models import League
from .module import SportModule

log = logging.getLogger("fieldhouse")
_modules: dict[str, SportModule] = {}
_errors: dict[str, str] = {}


def load_all():
    from ..sports.declarative import DeclarativeModule
    from ..sports.nba import NBA
    from ..sports.nfl import NFL

    with session() as s:
        new = not s.scalars(select(League.id).limit(1)).first()
    # To ship a hand-written module, add its class here. Everything else picks it up from its spec.
    for cls in (NBA, NFL):
        m = cls()
        _modules[m.spec.id] = m
        with session() as s:
            if not s.get(League, m.spec.id):
                upsert(s, League, [dict(id=m.spec.id, sport=m.spec.sport, name=m.spec.name, kind="builtin",
                                        enabled=True, config=None)])
    if new and settings().starter_leagues:  # only on the very first start, so a league removed later stays removed
        for f in sorted((Path(__file__).parents[1] / "sports" / "starter").glob("*.json")):
            cfg = json.loads(f.read_text(encoding="utf-8"))
            with session() as s:
                upsert(s, League, [dict(id=cfg["id"], sport=cfg["sport"], name=cfg["name"], kind="custom", enabled=True, config=cfg)])
    with session() as s:
        customs = [(r.id, r.config) for r in s.scalars(select(League).where(League.kind == "custom"))]
    for lid, cfg in customs:
        try:
            _modules[lid] = DeclarativeModule.from_config(cfg)
        except Exception as e:  # one broken custom league never stops the others
            _errors[lid] = str(e)
            log.exception("custom league %s failed to load", lid)


def get(league_id: str) -> SportModule | None:
    return _modules.get(league_id)


def put(m: SportModule):
    _modules[m.spec.id] = m


def drop(league_id: str):
    _modules.pop(league_id, None)


def enabled() -> list[str]:
    with session() as s:
        return [r.id for r in s.scalars(select(League).where(League.enabled).order_by(League.created_at))
                if r.id in _modules]
