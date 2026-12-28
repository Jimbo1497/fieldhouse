"""Runs after test_flow has finished the games: lines are graded once, and only a truly late line counts as closing."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.db import engine as db, session, utcnow
from app.models import Game, OddsCurrent, PropRecord, PropResult
from app.odds import track


def rec(**k):
    return PropRecord(**{**dict(side="over", line=20.5, price=110), **k})


def cur(start, minutes, **k):
    return OddsCurrent(**{**dict(line=20.5, over=-120, under=100, available=True, seen_at=start - timedelta(minutes=minutes)), **k})


def test_closing_line_value():
    t = datetime(2026, 1, 1)
    a = track.closing(rec(), cur(t, 10), t)
    p = (120 / 220) / (120 / 220 + 0.5)
    assert a["close_prob"] == pytest.approx(p) and a["clv"] == pytest.approx(p * 2.1 - 1) and a["beat_close"]
    assert track.closing(rec(side="under", price=-105), cur(t, 10), t)["beat_close"] is False
    assert track.closing(rec(), cur(t, 90), t) == {} and track.closing(rec(), cur(t, -5), t) == {} and track.closing(rec(), None, t) == {}
    assert track.closing(rec(), cur(t, 5, available=False), t) == {}
    b = track.closing(rec(), cur(t, 5, line=22.5), t)
    assert b["beat_close"] and "clv" not in b  # a different line has no comparable price
    assert track.closing(rec(side="under"), cur(t, 5, line=22.5), t)["beat_close"] is False


def test_graded_once(client, league):
    with session() as s:
        if s.scalar(select(Game.status).where(Game.id == "testball:next0")) != "final":
            pytest.skip("needs the finished games from test_flow")
        rows = s.execute(select(PropRecord, PropResult).join(PropResult, PropResult.record_id == PropRecord.id)).all()
        assert len(rows) >= 3 and track.settle("testball") == 0
        for r, o in rows:  # everyone who played scored 11
            if o.result == "void":
                assert o.actual is None
            else:
                assert o.actual == 11 and o.result == ("win" if (11 > r.line) == (r.side == "over") else "loss")
            assert o.close_line is None  # the last confirmation came many hours before the start
    d = client.get("/api/odds/results/summary?league=testball").json()
    n = d["tracked"]["counts"]
    assert n["recorded"] == (d["tracked"]["overall"] or {"n": 0})["n"] + n["void"] + n["push"] + n["open"] + n["awaiting"]
    assert client.get("/api/odds/results?stage=tracked&status=loss").status_code == 200
    with pytest.raises(Exception, match="immutable"):
        with db.begin() as c:
            c.execute(text("update prop_results set result = 'win'"))
    assert utcnow()
