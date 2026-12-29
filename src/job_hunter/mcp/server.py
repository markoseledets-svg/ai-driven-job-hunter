from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from uuid import UUID

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AuthProvider
from fastmcp.server.middleware import Middleware
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.requests import Request
from starlette.responses import JSONResponse

from job_hunter.core.exceptions import BadRequestError, NotFoundError
from job_hunter.db.enums import VacancyStatus
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.db.repo.vacancy_repo import VacancyRepository
from job_hunter.db.session import readonly_session
from job_hunter.schemas.mcp_schemas import McpSkillGapsSummary, McpVacancyDetail
from job_hunter.schemas.profile_schemas import ProfileResponse
from job_hunter.schemas.vacancy_schemas import (
    SortOrder,
    VacancyListQuery,
    VacancyListResponse,
    VacancySortBy,
)
from job_hunter.services.mcp_service import McpReadService


def _build_service(session: AsyncSession) -> McpReadService:
    return McpReadService(VacancyRepository(session), ProfileRepository(session))


def create_mcp_server(
    *,
    session_maker: async_sessionmaker[AsyncSession],
    auth: AuthProvider | None = None,
    middleware: Sequence[Middleware] | None = None,
    engine: AsyncEngine | None = None,
) -> FastMCP:
    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        try:
            yield {}
        finally:
            if engine is not None:
                await engine.dispose()

    mcp = FastMCP(
        name="job-hunter",
        auth=auth,
        middleware=middleware,
        lifespan=lifespan,
        mask_error_details=True,
    )

    @mcp.tool
    async def list_vacancies(
        status: list[VacancyStatus] | None = None,
        source: str | None = None,
        min_score: int | None = None,
        max_score: int | None = None,
        search: str | None = None,
        sort_by: VacancySortBy = VacancySortBy.FETCHED_AT,
        sort_order: SortOrder = SortOrder.DESC,
        limit: int = 20,
        offset: int = 0,
    ) -> VacancyListResponse:
        """Search and filter tracked vacancies without raw descriptions."""
        try:
            query = VacancyListQuery(
                status=status,
                source=source,
                min_score=min_score,
                max_score=max_score,
                search=search,
                sort_by=sort_by,
                sort_order=sort_order,
                limit=limit,
                offset=offset,
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from None

        async with readonly_session(session_maker) as session:
            return await _build_service(session).list_vacancies(query)

    @mcp.tool
    async def get_vacancy(vacancy_id: str) -> McpVacancyDetail:
        """Fetch full vacancy details with sanitized description wrapped in <vacancy> tags."""
        try:
            parsed_id = UUID(vacancy_id)
        except ValueError:
            raise ToolError("Invalid vacancy_id UUID.") from None

        try:
            async with readonly_session(session_maker) as session:
                return await _build_service(session).get_vacancy(parsed_id)
        except NotFoundError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool
    async def get_candidate_profile() -> ProfileResponse:
        """Return the candidate resume and search profile for fit analysis and interview prep."""
        try:
            async with readonly_session(session_maker) as session:
                return await _build_service(session).get_candidate_profile()
        except NotFoundError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool
    async def get_skill_gaps_summary(
        days: int = 30,
        min_score: int | None = 60,
        top_n: int = 15,
    ) -> McpSkillGapsSummary:
        """Aggregate the most frequent missing and matched skills across recent scored vacancies."""
        try:
            async with readonly_session(session_maker) as session:
                return await _build_service(session).get_skill_gaps_summary(
                    days=days,
                    min_score=min_score,
                    top_n=top_n,
                )
        except BadRequestError as exc:
            raise ToolError(str(exc)) from None

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "mcp"})

    return mcp
