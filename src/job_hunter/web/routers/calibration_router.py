from uuid import UUID

from fastapi import APIRouter

from job_hunter.schemas.calibration_schemas import (
    CalibrationCreate,
    CalibrationResponse,
    CalibrationUpdate,
)
from job_hunter.web.dependencies import CalibrationServiceDep, RequireAdminDep

router = APIRouter(prefix="/calibration-examples", tags=["Calibration Examples"])


@router.get("", response_model=list[CalibrationResponse], status_code=200)
async def list_calibration_examples(
    service: CalibrationServiceDep,
    _: RequireAdminDep,
    is_active: bool | None = None,
) -> list[CalibrationResponse]:
    return await service.list_calibration_examples(is_active=is_active)


@router.get("/{example_id}", response_model=CalibrationResponse, status_code=200)
async def get_calibration_example(
    example_id: UUID,
    service: CalibrationServiceDep,
    _: RequireAdminDep,
) -> CalibrationResponse:
    return await service.get_calibration_example(example_id=example_id)


@router.post("", response_model=CalibrationResponse, status_code=201)
async def create_calibration_example(
    payload: CalibrationCreate,
    service: CalibrationServiceDep,
    _: RequireAdminDep,
) -> CalibrationResponse:
    return await service.create_calibration_example(example=payload)


@router.patch("/{example_id}", response_model=CalibrationResponse, status_code=200)
async def update_calibration_example(
    example_id: UUID,
    payload: CalibrationUpdate,
    service: CalibrationServiceDep,
    _: RequireAdminDep,
) -> CalibrationResponse:
    return await service.update_calibration_example(example_id=example_id, update_data=payload)


@router.delete("/{example_id}", status_code=204)
async def delete_calibration_example(
    example_id: UUID,
    service: CalibrationServiceDep,
    _: RequireAdminDep,
) -> None:
    await service.delete_calibration_example(example_id=example_id)
