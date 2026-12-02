import logging
from uuid import UUID

from job_hunter.core.exceptions import NotFoundError
from job_hunter.db.models import CalibrationExample
from job_hunter.db.repo.calibration_repo import CalibrationRepository
from job_hunter.schemas.calibration_schemas import (
    CalibrationCreate,
    CalibrationResponse,
    CalibrationUpdate,
)

logger = logging.getLogger(__name__)


class CalibrationService:
    def __init__(self, calibration_repo: CalibrationRepository) -> None:
        self._calibration_repository = calibration_repo

    async def _get_example_orm(self, example_id: UUID) -> CalibrationExample:
        example = await self._calibration_repository.get_by_id(example_id)
        if not example:
            raise NotFoundError("Calibration example not found")
        return example

    async def create_calibration_example(self, example: CalibrationCreate) -> CalibrationResponse:
        calibration_example = self._calibration_repository.add(**example.model_dump())
        await self._calibration_repository._session.commit()
        await self._calibration_repository._session.refresh(calibration_example)
        logger.info("Created calibration example id=%s", calibration_example.id)
        return CalibrationResponse.model_validate(calibration_example)

    async def list_calibration_examples(
        self,
        is_active: bool | None = None,
    ) -> list[CalibrationResponse]:
        examples = await self._calibration_repository.list_examples(is_active=is_active)
        return [CalibrationResponse.model_validate(example) for example in examples]

    async def get_calibration_example(self, example_id: UUID) -> CalibrationResponse:
        example = await self._get_example_orm(example_id)
        return CalibrationResponse.model_validate(example)

    async def update_calibration_example(
        self,
        example_id: UUID,
        update_data: CalibrationUpdate,
    ) -> CalibrationResponse:
        example = await self._get_example_orm(example_id)
        for field_name, value in update_data.model_dump(exclude_unset=True).items():
            setattr(example, field_name, value)
        await self._calibration_repository._session.commit()
        await self._calibration_repository._session.refresh(example)
        logger.info("Updated calibration example id=%s", example_id)
        return CalibrationResponse.model_validate(example)

    async def delete_calibration_example(self, example_id: UUID) -> None:
        await self._calibration_repository.delete_by_id(example_id)
        await self._calibration_repository._session.commit()
        logger.info("Deleted calibration example id=%s", example_id)
