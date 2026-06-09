"""Database configuration helpers.

Keep this module dependency-light so URL selection can be tested without
importing SQLModel or optional runtime packages.
"""
from pathlib import Path
from typing import Mapping, Optional
from urllib.parse import urlsplit, urlunsplit
import os


DATABASE_URL_ENV = "DATABASE_URL"
DEFAULT_DATABASE_FILENAME = "game.db"


def default_sqlite_database_url(base_dir: Optional[Path] = None) -> str:
    """Return the default SQLite URL under v2/data."""
    root = Path(base_dir) if base_dir is not None else Path(__file__).resolve().parents[2]
    db_path = (root / "data" / DEFAULT_DATABASE_FILENAME).resolve()
    return f"sqlite:///{db_path.as_posix()}"


def resolve_database_url(
    db_url: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
    base_dir: Optional[Path] = None,
) -> str:
    """Resolve the effective database URL.

    Precedence:
    1. Explicit constructor argument
    2. DATABASE_URL environment variable
    3. Local SQLite file under v2/data
    """
    if db_url and db_url.strip():
        return db_url.strip()

    env = environ if environ is not None else os.environ
    env_url = env.get(DATABASE_URL_ENV, "").strip()
    if env_url:
        return env_url

    return default_sqlite_database_url(base_dir)


def ensure_sqlite_parent_dir(db_url: str) -> None:
    """Create the parent directory for file-backed SQLite URLs."""
    if not db_url.startswith("sqlite:///"):
        return

    path_text = db_url[len("sqlite:///") :]
    if not path_text or path_text == ":memory:":
        return

    Path(path_text).expanduser().parent.mkdir(parents=True, exist_ok=True)


def safe_database_url(db_url: str) -> str:
    """Mask credentials before logging a database URL."""
    parsed = urlsplit(db_url)
    if not parsed.password:
        return db_url

    username = parsed.username or ""
    hostname = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{username}:***@{hostname}{port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
