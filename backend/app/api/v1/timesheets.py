import asyncio
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import enforce_branch_scope, get_current_user, require_roles, resolve_driver_for_user
from app.models.admin import User
from app.models.driver import DriverCard
from app.models.enums import ShiftStatusEnum, SystemRoleEnum
from app.models.fleet import Equipment
from app.models.forms import ShiftReport
from app.schemas.base import CamelModel
from app.schemas.timesheets import (
    LastMeterStateResponse,
    ShiftModerateRequest,
    ShiftReportCreate,
    ShiftReportResponse,
)
from app.services.ocr_service import get_ocr_status, recognize_meter_image
from app.services.timesheets_service import (
    approve_shift_report,
    get_last_meter_state,
    moderate_shift_report,
    serialize_shift,
    submit_shift_report,
)

router = APIRouter(prefix="/timesheets", tags=["Timesheets & ESM-7 Shift Reports"])


class OcrMeterRequest(CamelModel):
    image_base64: Optional[str] = None
    equipment_id: Optional[str] = None
    equipment_type: str = "excavator"
    meter_kind: Literal["hour_meter", "odometer"] = "hour_meter"
    stage: Literal["start", "stop", "both"] = "stop"
    previous_stop_value: Optional[float] = None


@router.get("/ocr-status")
async def ocr_status(
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Check whether local/cloud OCR weights are installed for meter photo recognition."""
    return await asyncio.to_thread(get_ocr_status)


@router.get("/last-meter/{equipment_id}", response_model=LastMeterStateResponse)
async def last_meter_for_equipment(
    equipment_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LastMeterStateResponse:
    """Return latest shift STOP reading so the next shift opens with START = previous STOP."""
    eq = (await db.execute(select(Equipment).where(Equipment.id == equipment_id))).scalar_one_or_none()
    if not eq:
        raise HTTPException(status_code=404, detail="Техника не найдена")
    enforce_branch_scope(current_user, eq.branch_id)
    return await get_last_meter_state(db, equipment_id, eq.branch_id)


@router.post("/shifts/submit", response_model=ShiftReportResponse, status_code=status.HTTP_201_CREATED)
async def submit_shift(
    payload: ShiftReportCreate,
    current_user: User = Depends(
        require_roles(
            SystemRoleEnum.admin,
            SystemRoleEnum.top_manager,
            SystemRoleEnum.fleet_manager,
            SystemRoleEnum.driver,
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> ShiftReportResponse:
    enforce_branch_scope(current_user, payload.branch_id)
    own_driver = await resolve_driver_for_user(
        db,
        current_user,
        requested_driver_id=payload.driver_id,
        branch_id=payload.branch_id,
    )
    if own_driver is not None:
        if payload.card_last4:
            own_card = (
                await db.execute(
                    select(DriverCard).where(
                        DriverCard.branch_id == payload.branch_id,
                        DriverCard.driver_id == own_driver.id,
                        DriverCard.card_last4 == payload.card_last4,
                    )
                )
            ).scalar_one_or_none()
            if not own_card:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Указанная корпоративная карта не принадлежит вашему профилю водителя",
                )
        payload = payload.model_copy(
            update={
                "driver_id": own_driver.id,
                "operator_name": own_driver.name,
                "driver_phone": own_driver.phone,
            }
        )
    return await submit_shift_report(db, payload)


@router.get("/shifts", response_model=List[ShiftReportResponse])
async def list_shifts(
    branch_id: Optional[str] = Query(default="all"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    equipment_id: Optional[str] = Query(default=None),
    shift_status: Optional[ShiftStatusEnum] = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[ShiftReportResponse]:
    scoped = enforce_branch_scope(current_user, branch_id)
    own_driver = await resolve_driver_for_user(db, current_user, branch_id=scoped)
    stmt = select(ShiftReport).order_by(ShiftReport.doc_date.desc(), ShiftReport.created_at.desc())
    if scoped and scoped != "all":
        stmt = stmt.where(ShiftReport.branch_id == scoped)
    if own_driver is not None:
        stmt = stmt.where(ShiftReport.driver_id == own_driver.id)
    if date_from:
        stmt = stmt.where(ShiftReport.doc_date >= date_from)
    if date_to:
        stmt = stmt.where(ShiftReport.doc_date <= date_to)
    if equipment_id:
        stmt = stmt.where(ShiftReport.equipment_id == equipment_id)
    if shift_status:
        stmt = stmt.where(ShiftReport.status == shift_status)

    rows = (await db.execute(stmt)).scalars().all()
    eq_rows = (await db.execute(select(Equipment))).scalars().all()
    eq_map = {e.id: e.name for e in eq_rows}
    return [serialize_shift(s, eq_map.get(s.equipment_id, "")) for s in rows]


@router.post("/shifts/{shift_id}/approve", response_model=ShiftReportResponse)
async def approve_shift(
    shift_id: str,
    current_user: User = Depends(
        require_roles(SystemRoleEnum.admin, SystemRoleEnum.top_manager, SystemRoleEnum.fleet_manager)
    ),
    db: AsyncSession = Depends(get_db),
) -> ShiftReportResponse:
    row = (await db.execute(select(ShiftReport).where(ShiftReport.id == shift_id))).scalar_one_or_none()
    if row:
        enforce_branch_scope(current_user, row.branch_id)
    return await approve_shift_report(db, shift_id)


@router.patch("/shifts/{shift_id}/moderate", response_model=ShiftReportResponse)
@router.post("/shifts/{shift_id}/moderate", response_model=ShiftReportResponse)
async def moderate_shift(
    shift_id: str,
    payload: ShiftModerateRequest,
    current_user: User = Depends(
        require_roles(SystemRoleEnum.admin, SystemRoleEnum.top_manager, SystemRoleEnum.fleet_manager)
    ),
    db: AsyncSession = Depends(get_db),
) -> ShiftReportResponse:
    row = (await db.execute(select(ShiftReport).where(ShiftReport.id == shift_id))).scalar_one_or_none()
    if row:
        enforce_branch_scope(current_user, row.branch_id)
    return await moderate_shift_report(db, shift_id, payload)


@router.post("/ocr-meter")
async def ocr_hour_meter(
    payload: OcrMeterRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Recognize hour meter / odometer image or return a safe manual START/STOP reminder."""
    prev_stop = payload.previous_stop_value
    eq_type = payload.equipment_type
    if payload.equipment_id:
        eq = (await db.execute(select(Equipment).where(Equipment.id == payload.equipment_id))).scalar_one_or_none()
        if eq:
            enforce_branch_scope(current_user, eq.branch_id)
            eq_type = eq.equipment_type.value
            if prev_stop is None:
                state = await get_last_meter_state(db, eq.id, eq.branch_id)
                prev_stop = state.total_mileage_km if payload.meter_kind == "odometer" else state.next_start_hours

    return await asyncio.to_thread(
        recognize_meter_image,
        image_base64=payload.image_base64,
        meter_kind=payload.meter_kind,
        equipment_type=eq_type,
        stage=payload.stage,
        previous_stop_value=prev_stop,
    )
