"""Provider keys. They come from the environment, or are saved encrypted from the Settings page. Nothing here returns a key
to the browser: the API only says whether one exists and where it came from."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from ..config import settings
from ..db import session
from ..models import OddsProvider
from .providers import PROVIDERS


def _box() -> Fernet:
    s = settings()
    if s.odds_secret_key:
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(s.odds_secret_key.encode()).digest()))
    f = s.data_dir / "odds_secret.key"
    if not f.exists():
        f.touch(mode=0o600)
        f.write_bytes(Fernet.generate_key())
    return Fernet(f.read_bytes())


def save(pid: str, key: str | None):
    with session() as s:
        s.get(OddsProvider, pid).secret = _box().encrypt(key.encode()).decode() if key else None


OPEN = "none needed"


def source(pid: str, row: OddsProvider) -> str | None:
    if PROVIDERS[pid].keyless:
        return OPEN
    return "environment" if getattr(settings(), PROVIDERS[pid].env).strip() else "saved" if row.secret else None


def key(pid: str, row: OddsProvider) -> str | None:
    if PROVIDERS[pid].keyless:
        return OPEN
    env = getattr(settings(), PROVIDERS[pid].env).strip()
    if env or not row.secret:
        return env or None
    try:
        return _box().decrypt(row.secret.encode()).decode()
    except InvalidToken:  # the encryption key was changed or lost: the saved value is useless, and must be entered again
        return None
