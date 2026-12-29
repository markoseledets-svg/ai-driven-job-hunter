from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    db_url: str
    test_db_url: str | None = None
    db_ssl_root_cert: str | None = None

    # db pool
    pool_size: int = 5
    max_overflow: int = 5
    pool_timeout: int = 30

    # allowed email senders for imap
    allowed_emails: frozenset[str] = frozenset()

    # imap configs
    imap_password: str | None = None
    imap_user: str | None = None
    imap_host: str = "imap.gmail.com"
    imap_mailbox: str = "INBOX"
    imap_port: int = 993

    # logging
    log_level: str = "INFO"
    log_format: Literal["console", "json"] = "console"

    # ai
    api_key: str | None = None
    use_vertexai: bool = False
    gcp_project: str | None = None
    gcp_location: str = "global"
    model: str = "gemini-4-hydrogen"
    ai_thinking_level: Literal["MINIMAL", "LOW", "MEDIUM", "HIGH"] | None = "LOW"
    max_ai_jobs_per_run: int = 30
    ai_batch_size: int = 8

    # public AI fit demo
    demo_ai_enabled: bool = False
    demo_ai_model: str | None = None
    demo_ai_thinking_level: Literal["MINIMAL", "LOW", "MEDIUM", "HIGH"] | None = "MINIMAL"
    demo_ai_max_output_tokens: int = 1024
    demo_ai_timeout_seconds: float = 15.0
    demo_ai_daily_limit: int = 10
    demo_ai_ip_hourly_limit: int = 2
    demo_ai_cache_ttl_seconds: int = 180
    demo_ai_max_concurrency: int = 4

    # tg bot
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    telegram_webhook_secret: str | None = None
    max_notifications_per_run: int = 20

    # admin panel user
    admin_user_login: str | None = None
    admin_user_password_hash: str | None = None
    admin_session_secret: str | None = None
    admin_session_ttl_seconds: int = 3600
    admin_session_refresh_window: int = 1800
    admin_session_max_lifetime_seconds: int = 86_400

    # env
    is_production: bool = False

    # cors allowed origins
    allowed_origins: list[str] = ["http://localhost", "http://localhost:8000"]

    # OTP
    otp_secret: str | None = None
    otp_session_secret: str | None = None
    otp_token_ttl: int = 180
    otp_max_attempts_per_token: int = 5

    # rate limiting
    rate_limit_enabled: bool = True
    rate_limit_general_max_requests: int = 60
    rate_limit_general_window_seconds: int = 60
    rate_limit_health_max_requests: int = 1000
    rate_limit_health_window_seconds: int = 60
    rate_limit_auth_login_max_requests: int = 5
    rate_limit_auth_login_window_seconds: int = 900
    rate_limit_auth_otp_max_requests: int = 5
    rate_limit_auth_otp_window_seconds: int = 300

    # monitoring and observability
    better_stack_actions_token: str | None = None
    better_stack_actions_ingestion_url: str | None = None
    better_stack_heartbeat_url: str | None = None
    gcs_logs_bucket: str | None = None

    # remote MCP server
    mcp_enabled: bool = False
    mcp_db_url: str | None = None
    mcp_base_url: str | None = None
    mcp_google_client_id: str | None = None
    mcp_google_client_secret: str | None = None
    mcp_allowed_email: str | None = None
    mcp_jwt_signing_key: str | None = None
    mcp_oauth_storage_dir: str = "/app/data/mcp_oauth"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8001
    mcp_db_pool_size: int = 2
    mcp_db_max_overflow: int = 2


settings = Settings()
