"""Database configuration helpers.

Keep this module dependency-light so URL selection can be tested without
importing SQLModel or optional runtime packages.
"""
from pathlib import Path
from dataclasses import dataclass
from typing import Mapping, Optional
from urllib.parse import urlsplit, urlunsplit
import os


DATABASE_URL_ENV = "DATABASE_URL"
DEFAULT_DATABASE_FILENAME = "game.db"


@dataclass(frozen=True)
class DatabaseConfigPolicy:
    database_url_env_key: str = DATABASE_URL_ENV
    default_data_dir_name: str = "data"
    default_database_filename: str = DEFAULT_DATABASE_FILENAME
    sqlite_url_prefix: str = "sqlite:///"
    sqlite_memory_path: str = ":memory:"
    password_mask: str = "***"


def default_sqlite_database_url(
    base_dir: Optional[Path] = None,
    policy: Optional[DatabaseConfigPolicy] = None,
) -> str:
    """Return the default SQLite URL under v2/data."""
    config_policy = policy or DatabaseConfigPolicy()
    root = Path(base_dir) if base_dir is not None else Path(__file__).resolve().parents[2]
    db_path = (root / config_policy.default_data_dir_name / config_policy.default_database_filename).resolve()
    return f"{config_policy.sqlite_url_prefix}{db_path.as_posix()}"


def resolve_database_url(
    db_url: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    base_dir: Optional[Path] = None,
    policy: Optional[DatabaseConfigPolicy] = None,
) -> str:
    """Resolve the effective database URL.

    Precedence:
    1. Explicit constructor argument
    2. DATABASE_URL environment variable
    3. Local SQLite file under v2/data
    """
    if db_url and db_url.strip():
        return db_url.strip()

    config_policy = policy or DatabaseConfigPolicy()
    env = environ if environ is not None else os.environ
    env_url = env.get(config_policy.database_url_env_key, "").strip()
    if env_url:
        return env_url

    return default_sqlite_database_url(base_dir, policy=config_policy)


def ensure_sqlite_parent_dir(
    db_url: str,
    policy: Optional[DatabaseConfigPolicy] = None,
) -> None:
    """Create the parent directory for file-backed SQLite URLs."""
    config_policy = policy or DatabaseConfigPolicy()
    if not db_url.startswith(config_policy.sqlite_url_prefix):
        return

    path_text = db_url[len(config_policy.sqlite_url_prefix) :]
    if not path_text or path_text == config_policy.sqlite_memory_path:
        return

    Path(path_text).expanduser().parent.mkdir(parents=True, exist_ok=True)


def safe_database_url(
    db_url: str,
    policy: Optional[DatabaseConfigPolicy] = None,
) -> str:
    """Mask credentials before logging a database URL."""
    config_policy = policy or DatabaseConfigPolicy()
    parsed = urlsplit(db_url)
    if not parsed.password:
        return db_url

    username = parsed.username or ""
    hostname = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{username}:{config_policy.password_mask}@{hostname}{port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
