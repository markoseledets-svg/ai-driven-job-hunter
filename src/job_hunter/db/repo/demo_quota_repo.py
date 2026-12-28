from datetime import date

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from job_hunter.db.models import DemoUsageQuota


class DemoQuotaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def try_consume_daily_slot(self, usage_date: date, daily_limit: int) -> int | None:
        if daily_limit <= 0:
            return None

        stmt = (
            insert(DemoUsageQuota)
            .values(usage_date=usage_date, used_count=1)
            .on_conflict_do_update(
                index_elements=[DemoUsageQuota.usage_date],
                set_={
                    "used_count": DemoUsageQuota.used_count + 1,
                    "updated_at": func.now(),
                },
                where=DemoUsageQuota.used_count < daily_limit,
            )
            .returning(DemoUsageQuota.used_count)
        )
        new_count = await self._session.scalar(stmt)
        return new_count if new_count is not None else None

    async def refund_daily_slot(self, usage_date: date) -> None:
        stmt = (
            update(DemoUsageQuota)
            .where(
                DemoUsageQuota.usage_date == usage_date,
                DemoUsageQuota.used_count > 0,
            )
            .values(
                used_count=DemoUsageQuota.used_count - 1,
                updated_at=func.now(),
            )
        )
        await self._session.execute(stmt)

    async def get_daily_usage(self, usage_date: date) -> int:
        stmt = select(DemoUsageQuota.used_count).where(DemoUsageQuota.usage_date == usage_date)
        return (await self._session.scalar(stmt)) or 0
