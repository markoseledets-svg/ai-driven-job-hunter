import ssl

from sqlalchemy.engine.url import URL, make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from job_hunter.core.config import settings

DB_URL = settings.db_url
POOL_SIZE = settings.pool_size
POOL_OVERFLOW = settings.max_overflow
POOL_TIMEOUT = settings.pool_timeout

_LOCAL_DB_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1", "db", "db_test", "postgres"})


def build_db_connection(
    db_url: str,
    *,
    ssl_root_cert: str | None = None,
) -> tuple[URL | str, dict[str, object]]:
    """Return SQLAlchemy URL and asyncpg connect_args with TLS for non-local hosts."""
    connect_args: dict[str, object] = {"statement_cache_size": 0}
    url = make_url(db_url)
    host = (url.host or "").strip().lower()
    if host in _LOCAL_DB_HOSTS:
        return db_url, connect_args

    ca_path = (ssl_root_cert or "").strip()
    if ca_path:
        clean_url = url.set(
            query={k: v for k, v in url.query.items() if k not in ("ssl", "sslmode")}
        )
        connect_args["ssl"] = ssl.create_default_context(cafile=ca_path)
        return clean_url, connect_args

    if "sslmode" in url.query:
        raw_sslmode = url.query["sslmode"]
        sslmode_val = raw_sslmode[0] if isinstance(raw_sslmode, tuple) else raw_sslmode
        clean_url = url.set(query={k: v for k, v in url.query.items() if k != "sslmode"})
        if "ssl" not in clean_url.query and isinstance(sslmode_val, str) and sslmode_val.strip():
            mode = sslmode_val.strip().lower()
            connect_args["ssl"] = False if mode == "disable" else mode
        return clean_url, connect_args

    if "ssl" not in url.query:
        connect_args["ssl"] = "require"
    return db_url, connect_args


_engine_url, _engine_connect_args = build_db_connection(
    DB_URL,
    ssl_root_cert=settings.db_ssl_root_cert,
)

engine = create_async_engine(
    _engine_url,
    echo=False,
    pool_size=POOL_SIZE,
    max_overflow=POOL_OVERFLOW,
    pool_timeout=POOL_TIMEOUT,
    pool_recycle=1800,
    pool_pre_ping=True,
    connect_args=_engine_connect_args,
)

async_session_maker = async_sessionmaker(
    engine,
    expire_on_commit=False,
)
