import argparse

from job_hunter.core.config import settings
from job_hunter.core.logging import configure_logging
from job_hunter.db.session import create_readonly_engine_and_session_maker
from job_hunter.mcp.auth import build_google_auth_provider, validate_mcp_http_settings
from job_hunter.mcp.middleware import EmailAllowlistMiddleware
from job_hunter.mcp.server import create_mcp_server


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Job Hunter MCP server.")
    parser.add_argument(
        "--transport",
        choices=("http", "stdio"),
        default="http",
        help="Transport protocol to serve (default: http).",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    configure_logging(
        level=settings.log_level,
        log_format=settings.log_format,
        service="mcp",
    )

    if args.transport == "stdio":
        db_url = settings.mcp_db_url or settings.db_url
        engine, session_maker = create_readonly_engine_and_session_maker(
            db_url,
            ssl_root_cert=settings.db_ssl_root_cert,
            pool_size=settings.mcp_db_pool_size,
            max_overflow=settings.mcp_db_max_overflow,
        )
        mcp = create_mcp_server(session_maker=session_maker, engine=engine)
        mcp.run(transport="stdio")
        return

    validate_mcp_http_settings(settings)
    if not settings.mcp_db_url:
        raise RuntimeError("Missing required MCP_DB_URL setting.")

    auth = build_google_auth_provider(settings)
    middleware = [EmailAllowlistMiddleware(settings.mcp_allowed_email)]
    engine, session_maker = create_readonly_engine_and_session_maker(
        settings.mcp_db_url,
        ssl_root_cert=settings.db_ssl_root_cert,
        pool_size=settings.mcp_db_pool_size,
        max_overflow=settings.mcp_db_max_overflow,
    )
    mcp = create_mcp_server(
        session_maker=session_maker,
        auth=auth,
        middleware=middleware,
        engine=engine,
    )
    mcp.run(
        transport="streamable-http",
        host=settings.mcp_host,
        port=settings.mcp_port,
    )


if __name__ == "__main__":
    main()
