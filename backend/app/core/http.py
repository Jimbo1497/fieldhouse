"""One polite, cached, size-capped HTTP path for every data source."""
import hashlib
import ipaddress
import json
import logging
import os
import socket
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from ..config import settings

log = logging.getLogger("fieldhouse.http")


class FetchError(Exception):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


@dataclass
class Fetched:
    path: Path
    changed: bool
    updated: datetime | None


class RateLimiter:
    """Minimum spacing per host."""
    def __init__(self, per_second=4.0):
        self.gap, self.next, self.lock = 1 / per_second, defaultdict(float), threading.Lock()

    def wait(self, host):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next[host])
            self.next[host] = at + self.gap
        time.sleep(max(0, at - now))


_limiter = RateLimiter()


def check_url(url: str):
    """Admins can enter URLs, so stop them pointing the server at itself or its private network."""
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        raise FetchError("Only https:// URLs are allowed")
    if p.username or p.password:
        raise FetchError("Do not put credentials in the URL")
    host = p.hostname
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        if "." not in host or host.endswith((".local", ".internal", ".localhost")):
            raise FetchError("That host is not a public address")
        try:
            ips = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in socket.getaddrinfo(host, 443)]
        except socket.gaierror:
            if not (os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")):
                raise FetchError(f"Could not resolve {host}")
            ips = []  # the outbound proxy resolves names
    if any(not i.is_global for i in ips):
        raise FetchError("That host is not a public address")


def fetch(url: str, *, max_age: int = 0, headers: dict | None = None, retries: int = 3) -> Fetched:
    """Download to the disk cache using ETags. `changed` is False when the source has nothing new."""
    s = settings()
    d = s.data_dir / "cache"
    d.mkdir(exist_ok=True)
    f = d / hashlib.sha256(url.encode()).hexdigest()[:32]
    mf = f.with_suffix(".json")
    meta = json.loads(mf.read_text()) if mf.exists() and f.exists() else {}

    def upd(m):
        return datetime.fromisoformat(m["updated"]) if m.get("updated") else None

    if meta and max_age and time.time() - meta["at"] < max_age:
        return Fetched(f, False, upd(meta))
    h = {"User-Agent": "fieldhouse-stats/1.0", **(headers or {})}
    if meta.get("etag"):
        h["If-None-Match"] = meta["etag"]
    cap = s.max_download_mb * 1_000_000
    last = None
    for attempt in range(retries + 1):
        cur = url
        try:
            with httpx.Client(timeout=httpx.Timeout(60, connect=15)) as c:
                for _ in range(6):
                    check_url(cur)
                    _limiter.wait(urlparse(cur).hostname)
                    with c.stream("GET", cur, headers=h) as r:
                        if r.status_code == 304:
                            meta["at"] = time.time()
                            mf.write_text(json.dumps(meta))
                            return Fetched(f, False, upd(meta))
                        if r.status_code in (301, 302, 303, 307, 308):
                            cur = urljoin(cur, r.headers["location"])
                            continue
                        if r.status_code == 429 or r.status_code >= 500:
                            ra = r.headers.get("retry-after", "")
                            last = FetchError(f"HTTP {r.status_code} from {urlparse(cur).hostname}", r.status_code)
                            time.sleep(min(60, int(ra)) if ra.isdigit() else 1.5 * 2 ** attempt)
                            break
                        if r.status_code >= 400:
                            raise FetchError(f"HTTP {r.status_code} from {urlparse(cur).hostname}", r.status_code)
                        n, sha = 0, hashlib.sha256()
                        tmp = f.with_suffix(f".{threading.get_ident()}.part")
                        with tmp.open("wb") as out:
                            for b in r.iter_bytes():
                                n += len(b)
                                if n > cap:
                                    raise FetchError(f"File is larger than {s.max_download_mb} MB")
                                sha.update(b)
                                out.write(b)
                        tmp.replace(f)
                        lm = r.headers.get("last-modified")
                        new = {"at": time.time(), "etag": r.headers.get("etag"), "sha": sha.hexdigest(), "url": url,
                               "updated": parsedate_to_datetime(lm).replace(tzinfo=None).isoformat() if lm else None}
                        mf.write_text(json.dumps(new))
                        return Fetched(f, new["sha"] != meta.get("sha"), upd(new))
                else:
                    raise FetchError("Too many redirects")
        except httpx.HTTPError as e:
            last = FetchError(f"{type(e).__name__} reaching {urlparse(cur).hostname}")
            if isinstance(e, httpx.ProxyError):
                break  # refused by network policy: retrying cannot help
            time.sleep(1.0 * 2 ** attempt)
    raise last or FetchError("Download failed")
