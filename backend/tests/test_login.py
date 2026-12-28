"""The password in front of the whole site."""
import pytest
from fastapi.testclient import TestClient

from app import login
from app.config import settings
from app.main import app

PW = "correct horse battery"


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(settings(), "site_password", PW)
    login._missed.clear()
    yield TestClient(app, follow_redirects=False)
    login._missed.clear()


def test_everything_is_closed_without_a_session(site):
    for u in ("/api/leagues", "/api/odds/status", "/api/admin/odds", "/api/docs", "/api/openapi.json", "/api/nothing"):
        assert site.get(u).status_code == 401, u
    assert "Password" in site.get("/").text and 'id="root"' not in site.get("/").text
    assert site.get("/assets/index.js").status_code == 401
    assert site.get("/api/health").json() == {"ok": True}


def test_signing_in_and_out(site):
    assert site.post("/login", data={"password": "wrong"}).status_code == 401 and not site.cookies
    r = site.post("/login", data={"password": PW}, headers={"x-forwarded-proto": "https"})
    c = r.headers["set-cookie"].lower()
    assert r.status_code == 303 and "httponly" in c and "samesite=lax" in c and "secure" in c and PW not in c
    r = site.post("/login", data={"password": PW})
    assert "secure" not in r.headers["set-cookie"].lower()
    assert site.get("/api/leagues").status_code == 200
    assert site.get("/api/admin/odds").status_code == 401  # controls still need the admin token
    site.post("/logout")
    assert site.get("/api/leagues").status_code == 401


def test_forged_and_expired_cookies_fail(site, monkeypatch):
    good = login._sign(9999999999)
    for v in ("", "x", "9999999999.", "9999999999." + "0" * 64, login._sign(1), good[:-1] + ("0" if good[-1] != "0" else "1"), "٣.٣", "9" * 5000):
        assert site.get("/api/leagues", headers={"cookie": f"fh_session={v}".encode()}).status_code == 401, v[:30]
    assert site.get("/api/leagues", headers={"cookie": f"fh_session={good}"}).status_code == 200
    monkeypatch.setattr(settings(), "site_password", PW + "2")
    assert site.get("/api/leagues", headers={"cookie": f"fh_session={good}"}).status_code == 401  # a new password ends old sessions


def test_guessing_is_slowed_but_a_session_keeps_working(site):
    site.post("/login", data={"password": PW})
    for _ in range(login.MISSES):
        site.post("/login", data={"password": "no"})
    assert site.post("/login", data={"password": PW}).status_code == 429 and site.get("/api/leagues").status_code == 200


def test_a_server_that_requires_login_stays_shut_without_a_good_password(monkeypatch):
    monkeypatch.setattr(settings(), "require_login", True)
    c = TestClient(app)
    for pw in ("", "short"):
        monkeypatch.setattr(settings(), "site_password", pw)
        assert c.get("/").status_code == 503 and c.get("/api/leagues").status_code == 503


def test_open_when_no_password_is_set():
    assert TestClient(app).get("/api/leagues").status_code == 200


def test_starter_leagues_are_valid():
    import json
    from pathlib import Path
    from app.sports.declarative import DeclarativeModule
    f = sorted((Path(login.__file__).parent / "sports" / "starter").glob("*.json"))
    assert [DeclarativeModule.from_config(json.loads(x.read_text())).spec.id for x in f] == ["nhl", "wnba"]
