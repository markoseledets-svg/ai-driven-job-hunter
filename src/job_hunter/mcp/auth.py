import logging

from fastmcp.server.auth.providers.google import GoogleProvider
from key_value.aio.stores.filetree import FileTreeStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

from job_hunter.core.config import Settings

logger = logging.getLogger(__name__)


def validate_mcp_http_settings(settings: Settings) -> None:
    if not settings.mcp_enabled:
        raise RuntimeError("MCP server is disabled (set MCP_ENABLED=true).")

    required = {
        "MCP_DB_URL": settings.mcp_db_url,
        "MCP_BASE_URL": settings.mcp_base_url,
        "MCP_GOOGLE_CLIENT_ID": settings.mcp_google_client_id,
        "MCP_GOOGLE_CLIENT_SECRET": settings.mcp_google_client_secret,
        "MCP_ALLOWED_EMAIL": settings.mcp_allowed_email,
        "MCP_JWT_SIGNING_KEY": settings.mcp_jwt_signing_key,
    }
    missing = [name for name, value in required.items() if not value or not value.strip()]
    if missing:
        raise RuntimeError(f"Missing required MCP settings: {', '.join(missing)}")

    signing_key = settings.mcp_jwt_signing_key
    if signing_key is None or len(signing_key.strip()) < 32:
        raise RuntimeError("MCP_JWT_SIGNING_KEY must be at least 32 characters.")

    base_url = settings.mcp_base_url
    if settings.is_production and (base_url is None or not base_url.strip().startswith("https://")):
        raise RuntimeError("MCP_BASE_URL must use https:// when IS_PRODUCTION is true.")


def build_google_auth_provider(settings: Settings) -> GoogleProvider:
    if (
        not settings.mcp_google_client_id
        or not settings.mcp_google_client_secret
        or not settings.mcp_base_url
        or not settings.mcp_jwt_signing_key
    ):
        raise RuntimeError("Missing required Google OAuth settings for MCP.")

    signing_key = settings.mcp_jwt_signing_key.strip()
    encrypted_store = FernetEncryptionWrapper(
        key_value=FileTreeStore(data_directory=settings.mcp_oauth_storage_dir, auto_create=True),
        source_material=signing_key,
        salt="job-hunter-mcp-oauth-storage",
    )
    return GoogleProvider(
        client_id=settings.mcp_google_client_id.strip(),
        client_secret=settings.mcp_google_client_secret.strip(),
        base_url=settings.mcp_base_url.strip().rstrip("/"),
        required_scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
        jwt_signing_key=signing_key,
        client_storage=encrypted_store,
    )
