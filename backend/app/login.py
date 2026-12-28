"""One password for the whole site. Off when SITE_PASSWORD is empty, which suits a run on your own computer.

A visitor who gives the password gets a signed cookie for 30 days. Changing the password signs everyone out."""
import hashlib
import hmac
import secrets
import time
from collections import deque
from urllib.parse import parse_qs

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .config import settings

COOKIE, DAYS, SHORTEST = "fh_session", 30, 12
MISSES, WINDOW = 20, 900  # wrong passwords allowed in total within this many seconds; a signed-in visitor is never affected
_missed: deque = deque()
HEAD = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin", "X-Robots-Tag": "noindex"}
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sign in, Fieldhouse</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#111214;color:#ececec;font:16px/1.5 system-ui,sans-serif}}main{{width:min(320px,86vw)}}h1{{font-size:26px;margin:0 0 20px}}
label{{display:block;color:#a5a7ab;font-size:14px;margin-bottom:6px}}input,button{{box-sizing:border-box;width:100%;min-height:46px;border-radius:6px;font:inherit}}input{{background:#1b1c1f;border:1px solid #44474d;color:inherit;padding:0 12px}}
button{{margin-top:14px;border:0;background:#f4773b;color:#141414;font-weight:600;cursor:pointer}}:focus-visible{{outline:2px solid #f4773b;outline-offset:2px}}p{{color:#ff9b8f;margin:14px 0 0}}</style>
<main><h1>Fieldhouse</h1>{body}</main></html>"""
FORM = '<form method="post" action="/login"><label for="p">Password</label><input id="p" name="password" type="password" autocomplete="current-password" required autofocus><button>Sign in</button>{note}</form>'


def _key() -> bytes:
    f = settings().data_dir / "session_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        f.chmod(0o600)
    return hashlib.sha256((f.read_text().strip() + "|" + settings().site_password).encode()).digest()


def _sign(until: int) -> str:
    return f"{until}.{hmac.new(_key(), str(until).encode(), hashlib.sha256).hexdigest()}"


def signed_in(request: Request) -> bool:
    v = request.cookies.get(COOKIE, "")
    until = v.split(".")[0]
    return until.isascii() and until.isdigit() and len(until) < 12 and int(until) > time.time() and hmac.compare_digest(v.encode(), _sign(int(until)).encode())


def _page(note="", status=200, body=None):
    return HTMLResponse(PAGE.format(body=body or FORM.format(note=f'<p role="alert">{note}</p>' if note else "")), status, HEAD)


async def gate(request: Request):
    """The answer that stops this request, or None to let it through."""
    s, path = settings(), request.url.path
    if path == "/api/health":  # says only that the app is up; hosts call it without a password
        return None
    if not s.site_password and not s.require_login:
        return None
    if len(s.site_password) < SHORTEST:
        return _page(status=503, body=f"<p>This site is closed until its owner sets SITE_PASSWORD to {SHORTEST} characters or more.</p>")
    if path == "/logout" and request.method == "POST":
        r = RedirectResponse("/", 303, HEAD)
        r.delete_cookie(COOKIE)
        return r
    if path == "/login" and request.method == "POST":
        now = time.time()
        while _missed and now - _missed[0] > WINDOW:
            _missed.popleft()
        if len(_missed) >= MISSES:
            return _page("Too many wrong passwords. Try again in 15 minutes.", 429)
        if int(request.headers.get("content-length") or 0) > 4000:
            return _page("That password is not right.", 413)
        given = parse_qs((await request.body())[:4000].decode("utf-8", "replace")).get("password", [""])[0]
        if not hmac.compare_digest(given.encode(), s.site_password.encode()):
            _missed.append(now)
            return _page("That password is not right.", 401)
        r = RedirectResponse("/", 303, HEAD)
        secure = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip() == "https"
        r.set_cookie(COOKIE, _sign(int(now) + DAYS * 86400), max_age=DAYS * 86400, httponly=True, samesite="lax", secure=secure)
        return r
    if signed_in(request):
        return RedirectResponse("/", 303, HEAD) if path == "/login" else None
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Sign in to continue. Reload the page."}, 401, HEAD)
    return _page(status=200 if path in ("/", "/login") else 401)
