"""Environment configuration. Secrets live here only and are never sent to the browser."""
import logging
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env",), extra="ignore")

    database_url: str = f"sqlite:///{ROOT / 'data' / 'fieldhouse.db'}"
    data_dir: Path = ROOT / "data"
    admin_token: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = ""  # needed together with the key
    cors_origins: str = ""
    site_password: str = ""       # asks every visitor to sign in. Required on a public server
    require_login: bool = False   # refuse to serve anything until site_password is set
    starter_leagues: bool = True  # add the leagues in app/sports/starter on the first start
    display_timezone: str = "America/New_York"
    refresh_minutes: int = 30
    live_minutes: int = 3
    enable_scheduler: bool = True
    enable_espn: bool = True
    history_seasons: int = 4  # current season plus three earlier ones
    train_threads: int = 3    # categories trained at once; 1 uses the least memory
    max_download_mb: int = 200
    api_rate_per_minute: int = 240
    # Odds feeds. A key set here wins over one saved in the Settings page. Kalshi needs none.
    propline_api_key: str = ""
    the_odds_api_key: str = ""
    sportsgameodds_api_key: str = ""
    parlayapi_api_key: str = ""
    therundown_api_key: str = ""
    enable_kalshi: bool = True    # open market data; no key exists for it
    odds_secret_key: str = ""     # encrypts keys saved from the Settings page; generated in data/ when empty
    odds_max_age_minutes: int = 30  # a line not confirmed for longer than this is marked stale and never called a best price


@lru_cache
def settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    if not s.admin_token:
        # No open admin area by default: make a token and keep it on the server.
        f = s.data_dir / "admin_token"
        if not f.exists():
            f.write_text(secrets.token_urlsafe(24))
            f.chmod(0o600)
        s.admin_token = f.read_text().strip()
        logging.getLogger("fieldhouse").warning("ADMIN_TOKEN not set; using the one in %s", f)
    return s
