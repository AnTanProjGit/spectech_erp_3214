import asyncio
from datetime import date, datetime, timezone
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import enforce_branch_scope, get_current_user, require_roles, resolve_driver_for_user
from app.models.admin import User
from app.models.audit import FuelAuditLog
from app.models.crm import CRMDeal
from app.models.customer import Client
from app.models.driver import Driver, DriverCard, DriverCardTransaction
from app.models.enums import PaymentCategoryEnum, SystemRoleEnum
from app.models.erp import RentalOrder
from app.models.fleet import Equipment
from app.models.forms import ShiftReport
from app.schemas.base import CamelModel
from app.schemas.drivers import DriverCardExpenseCreate, DriverCardExpenseResponse
from app.schemas.timesheets import ShiftReportCreate
from app.services.ocr_service import get_ocr_status, recognize_meter_image
from app.services.timesheets_service import get_last_meter_state, submit_shift_report

router = APIRouter(prefix="/driver-bot", tags=["Driver MAX Bot & Corporate Cards (5-Link Flow)"])


class DriverBotMeterStepRequest(CamelModel):
    equipment_id: str
    stage: Literal["start", "stop"] = "stop"
    meter_kind: Literal["hour_meter", "odometer"] = "hour_meter"
    image_base64: Optional[str] = None
    manual_value: Optional[float] = Field(default=None, ge=0)
    current_start_value: Optional[float] = Field(default=None, ge=0)


@router.post("/card-expenses", response_model=DriverCardExpenseResponse, status_code=status.HTTP_201_CREATED)
async def create_card_expense(
    payload: DriverCardExpenseCreate,
    current_user: User = Depends(
        require_roles(
            SystemRoleEnum.admin,
            SystemRoleEnum.top_manager,
            SystemRoleEnum.fleet_manager,
            SystemRoleEnum.accountant,
            SystemRoleEnum.driver,
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> DriverCardExpenseResponse:
    enforce_branch_scope(current_user, payload.branch_id)
    await resolve_driver_for_user(
        db,
        current_user,
        requested_driver_id=payload.driver_id,
        branch_id=payload.branch_id,
    )

    # 1. Verify driver belongs to branch_id
    drv = (
        await db.execute(
            select(Driver).where(Driver.id == payload.driver_id, Driver.branch_id == payload.branch_id)
        )
    ).scalar_one_or_none()
    if not drv:
        raise HTTPException(status_code=422, detail="Водитель не найден или не принадлежит участку")

    # 2. Verify corporate card belongs to driver + branch_id
    card = (
        await db.execute(
            select(DriverCard).where(
                DriverCard.branch_id == payload.branch_id,
                DriverCard.driver_id == payload.driver_id,
                DriverCard.card_last4 == payload.card_last4,
            )
        )
    ).scalar_one_or_none()
    if not card:
        raise HTTPException(status_code=422, detail="Корпоративная карта не привязана к водителю на этом участке")

    # 3. Verify source equipment belongs to branch_id
    src_eq = (
        await db.execute(
            select(Equipment).where(
                Equipment.id == payload.source_equipment_id, Equipment.branch_id == payload.branch_id
            )
        )
    ).scalar_one_or_none()
    if not src_eq:
        raise HTTPException(status_code=422, detail="Исходная единица техники не принадлежит участку")

    # 4. Verify optional client/order/deal/shift belong to same branch_id
    client_uuid: Optional[int] = None
    if payload.client_id:
        try:
            client_uuid = int(payload.client_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Некорректный числовой ID заказчика") from exc
        c_row = (
            await db.execute(
                select(Client).where(Client.id == client_uuid, Client.primary_branch_id == payload.branch_id)
            )
        ).scalar_one_or_none()
        if not c_row:
            raise HTTPException(status_code=422, detail="Заказчик не принадлежит указанному участку")

    if payload.order_id:
        o_row = (
            await db.execute(
                select(RentalOrder).where(
                    RentalOrder.id == payload.order_id, RentalOrder.branch_id == payload.branch_id
                )
            )
        ).scalar_one_or_none()
        if not o_row:
            raise HTTPException(status_code=422, detail="Заказ-наряд не принадлежит участку")

    if payload.deal_id:
        d_row = (
            await db.execute(
                select(CRMDeal).where(CRMDeal.id == payload.deal_id, CRMDeal.branch_id == payload.branch_id)
            )
        ).scalar_one_or_none()
        if not d_row:
            raise HTTPException(status_code=422, detail="Сделка CRM не принадлежит участку")

    if payload.shift_report_id:
        sh_row = (
            await db.execute(
                select(ShiftReport).where(
                    ShiftReport.id == payload.shift_report_id, ShiftReport.branch_id == payload.branch_id
                )
            )
        ).scalar_one_or_none()
        if not sh_row:
            raise HTTPException(status_code=422, detail="Сменный рапорт не принадлежит участку")

    # 5. Intra-branch fuel_for_equipment validation
    target_eq: Optional[Equipment] = None
    if payload.payment_category.value == "fuel_for_equipment":
        if not payload.target_equipment_id:
            raise HTTPException(status_code=422, detail="Укажите принимающую технику для перелива ГСМ")
        target_eq = (
            await db.execute(
                select(Equipment).where(
                    Equipment.id == payload.target_equipment_id, Equipment.branch_id == payload.branch_id
                )
            )
        ).scalar_one_or_none()
        if not target_eq:
            raise HTTPException(
                status_code=422,
                detail="Межфилиальный перелив ГСМ запрещён: принимающая техника должна принадлежать тому же участку",
            )

    if payload.target_driver_id:
        td = (
            await db.execute(
                select(Driver).where(Driver.id == payload.target_driver_id, Driver.branch_id == payload.branch_id)
            )
        ).scalar_one_or_none()
        if not td:
            raise HTTPException(status_code=422, detail="Целевой водитель не принадлежит указанному участку")

    reallocated = target_eq is not None
    if reallocated and target_eq is not None:
        target_eq.fuel_cost_month += payload.amount_rub
    elif payload.payment_category.value == "fuel_own_tank":
        src_eq.fuel_cost_month += payload.amount_rub
    elif payload.payment_category.value == "parts":
        src_eq.repair_cost_month += payload.amount_rub
    else:
        src_eq.overheads_allocated += payload.amount_rub

    tx = DriverCardTransaction(
        branch_id=payload.branch_id,
        card_id=card.id,
        driver_id=payload.driver_id,
        source_equipment_id=payload.source_equipment_id,
        target_equipment_id=payload.target_equipment_id,
        target_driver_id=payload.target_driver_id,
        shift_report_id=payload.shift_report_id,
        client_id=client_uuid,
        order_id=payload.order_id,
        deal_id=payload.deal_id,
        doc_date=date.today(),
        payment_category=PaymentCategoryEnum(payload.payment_category.value),
        liters=payload.liters,
        amount_rub=payload.amount_rub,
        reallocated_to_target=reallocated,
        site_name=payload.site_name,
        comment=payload.comment,
    )
    db.add(tx)
    await db.commit()
    await db.refresh(tx)

    month_txs = (
        await db.execute(
            select(DriverCardTransaction).where(
                DriverCardTransaction.branch_id == payload.branch_id,
                DriverCardTransaction.driver_id == payload.driver_id,
                DriverCardTransaction.period_year == tx.period_year,
                DriverCardTransaction.period_month == tx.period_month,
            )
        )
    ).scalars().all()
    spent = sum((t.amount_rub for t in month_txs), 0.0)
    src_balance = card.monthly_limit_rub - spent

    return DriverCardExpenseResponse(
        id=str(tx.id),
        branch_id=payload.branch_id,
        driver_id=payload.driver_id,
        card_last4=payload.card_last4,
        source_equipment_id=payload.source_equipment_id,
        shift_report_id=payload.shift_report_id,
        client_id=payload.client_id,
        client_name=payload.client_name,
        order_id=payload.order_id,
        deal_id=payload.deal_id,
        payment_category=payload.payment_category,
        target_equipment_id=payload.target_equipment_id,
        target_driver_id=payload.target_driver_id,
        liters=payload.liters,
        amount_rub=payload.amount_rub,
        site_name=payload.site_name,
        receipt_photo_url=payload.receipt_photo_url,
        comment=payload.comment,
        reallocated_to_target=reallocated,
        source_driver_balance_rub=src_balance,
        target_driver_balance_rub=None,
        erp_crm_notified=True,
        created_at=tx.created_at or datetime.now(timezone.utc),
    )


@router.get("/monthly-reconciliation/{driver_id}")
async def get_driver_monthly_reconciliation(
    driver_id: str,
    month: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    drv = (await db.execute(select(Driver).where(Driver.id == driver_id))).scalar_one_or_none()
    if not drv:
        raise HTTPException(status_code=404, detail="Водитель не найден")
    enforce_branch_scope(current_user, drv.branch_id)
    await resolve_driver_for_user(
        db,
        current_user,
        requested_driver_id=driver_id,
        branch_id=drv.branch_id,
    )

    now = date.today()
    if month and "-" in month:
        y_str, m_str = month.split("-")[:2]
        year, mon = int(y_str), int(m_str)
    else:
        year, mon = now.year, now.month

    card = (
        await db.execute(select(DriverCard).where(DriverCard.driver_id == driver_id, DriverCard.is_active.is_(True)))
    ).scalar_one_or_none()
    txs = (
        await db.execute(
            select(DriverCardTransaction).where(
                DriverCardTransaction.driver_id == driver_id,
                DriverCardTransaction.period_year == year,
                DriverCardTransaction.period_month == mon,
            )
        )
    ).scalars().all()
    logs = (
        await db.execute(
            select(FuelAuditLog).where(
                FuelAuditLog.driver_id == driver_id,
                FuelAuditLog.period_year == year,
                FuelAuditLog.period_month == mon,
            )
        )
    ).scalars().all()

    total_spent = sum((t.amount_rub for t in txs), 0.0)
    reallocated_rub = sum((t.amount_rub for t in txs if t.reallocated_to_target), 0.0)
    fuel_dev_rub = sum((l.deviation_rub for l in logs), 0.0)
    limit_rub = card.monthly_limit_rub if card else 0.0

    return {
        "driverId": drv.id,
        "branchId": drv.branch_id,
        "driverName": drv.name,
        "month": f"{year:04d}-{mon:02d}",
        "cardLast4": card.card_last4 if card else None,
        "monthlyLimitRub": float(limit_rub),
        "spentRub": float(total_spent),
        "remainingBalanceRub": float(limit_rub - total_spent),
        "reallocatedFuelRub": float(reallocated_rub),
        "fuelDeviationRub": float(fuel_dev_rub),
        "transactionsCount": len(txs),
        "auditAlertsCount": len(logs),
        "transactions": [
            {
                "id": str(t.id),
                "date": t.doc_date.isoformat(),
                "category": t.payment_category.value,
                "sourceEquipmentId": t.source_equipment_id,
                "targetEquipmentId": t.target_equipment_id,
                "liters": float(t.liters or 0),
                "amountRub": float(t.amount_rub),
                "reallocatedToTarget": t.reallocated_to_target,
                "siteName": t.site_name or "",
                "comment": t.comment or "",
            }
            for t in txs
        ],
    }


@router.get("/shift-template/{equipment_id}")
async def get_driver_bot_shift_template(
    equipment_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Return prefilled START (= previous shift STOP) and safe Russian bot reminder regardless of OCR status."""
    eq = (await db.execute(select(Equipment).where(Equipment.id == equipment_id))).scalar_one_or_none()
    if not eq:
        raise HTTPException(status_code=404, detail="Техника не найдена")
    enforce_branch_scope(current_user, eq.branch_id)

    meter_state = await get_last_meter_state(db, eq.id, eq.branch_id)
    ocr_info = await asyncio.to_thread(get_ocr_status)

    prev_note = (
        f"из прошлой смены {meter_state.last_shift_number} ({meter_state.last_shift_date.isoformat()})"
        if meter_state.last_shift_number and meter_state.last_shift_date
        else "из текущего счётчика техники"
    )

    if ocr_info["ready"]:
        prompt_text = (
            f"Новая смена по технике [{eq.inventory_number}] {eq.name}. "
            f"В ячейку START (начало смены) подставлено {meter_state.next_start_hours:g} {meter_state.meter_unit} ({prev_note}). "
            "Отправьте фото счётчика для OCR или введите значения вручную в ячейки START и STOP (конец смены)."
        )
    else:
        prompt_text = (
            f"Новая смена по технике [{eq.inventory_number}] {eq.name}. "
            f"В ячейку START (начало смены) автоматически перенесено значение STOP ({meter_state.next_start_hours:g} {meter_state.meter_unit}) {prev_note}. "
            "OCR сейчас не подключён — загрузите фото счётчика для подтверждения или введите показания вручную "
            "в ячейки START (начало смены) и STOP (конец смены)."
        )

    return {
        "equipmentId": eq.id,
        "branchId": eq.branch_id,
        "inventoryNumber": eq.inventory_number,
        "equipmentName": eq.name,
        "plateNumber": eq.plate_number,
        "startValue": meter_state.next_start_hours,
        "stopValue": None,
        "meterUnit": meter_state.meter_unit,
        "odometerUnit": meter_state.odometer_unit,
        "totalMileageKm": meter_state.total_mileage_km,
        "source": meter_state.source,
        "lastShiftNumber": meter_state.last_shift_number,
        "lastShiftDate": meter_state.last_shift_date.isoformat() if meter_state.last_shift_date else None,
        "ocrReady": bool(ocr_info["ready"]),
        "ocrEngine": ocr_info["activeEngine"],
        "requiresManualOrPhoto": not bool(ocr_info["ready"]),
        "promptText": prompt_text,
        "fields": {
            "START": {
                "label": "START — начало смены",
                "value": meter_state.next_start_hours,
                "unit": meter_state.meter_unit,
                "fromPreviousStop": meter_state.source == "previous_shift_stop",
            },
            "STOP": {
                "label": "STOP — конец смены",
                "value": None,
                "unit": meter_state.meter_unit,
                "required": True,
            },
        },
    }


@router.post("/shifts/meter-step")
async def process_driver_bot_meter_step(
    payload: DriverBotMeterStepRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Process START or STOP photo/manual value from driver bot without ever crashing when OCR is absent."""
    eq = (await db.execute(select(Equipment).where(Equipment.id == payload.equipment_id))).scalar_one_or_none()
    if not eq:
        raise HTTPException(status_code=404, detail="Техника не найдена")
    enforce_branch_scope(current_user, eq.branch_id)

    meter_state = await get_last_meter_state(db, eq.id, eq.branch_id)
    unit = "км" if payload.meter_kind == "odometer" else "м/ч"
    base_start = (
        float(payload.current_start_value)
        if payload.current_start_value is not None
        else (meter_state.total_mileage_km if payload.meter_kind == "odometer" else meter_state.next_start_hours)
    )

    # 1. Explicit manual input always succeeds cleanly
    if payload.manual_value is not None:
        val = round(float(payload.manual_value), 1)
        start_val = val if payload.stage == "start" else round(base_start, 1)
        stop_val = val if payload.stage == "stop" else None
        warning = None
        delta = None
        if stop_val is not None:
            delta = round(max(0.0, stop_val - start_val), 1)
            if stop_val < start_val:
                warning = (
                    f"Значение STOP ({stop_val:g} {unit}) меньше START ({start_val:g} {unit}). "
                    "Смена будет помечена для проверки руководителем участка."
                )
        return {
            "accepted": True,
            "mode": "manual",
            "needsManualInput": False,
            "stage": payload.stage,
            "meterKind": payload.meter_kind,
            "unit": unit,
            "value": val,
            "startValue": start_val,
            "stopValue": stop_val,
            "delta": delta,
            "photoVerified": False,
            "warning": warning,
            "reminder": (
                warning
                or f"Принято вручную ({payload.stage.upper()}): {val:g} {unit}."
                + (" Следующая смена автоматически примет это значение STOP как START." if payload.stage == "stop" else "")
            ),
        }

    # 2. Photo OCR attempt (always graceful, never HTTP 500 on missing weights)
    if payload.image_base64 and payload.image_base64.strip():
        ocr_res = await asyncio.to_thread(
            recognize_meter_image,
            image_base64=payload.image_base64,
            meter_kind=payload.meter_kind,
            equipment_type=eq.equipment_type.value,
            stage=payload.stage,
            previous_stop_value=base_start,
        )
        if ocr_res.get("success") and ocr_res.get("detectedValue") is not None:
            val = round(float(ocr_res["detectedValue"]), 1)
            start_val = val if payload.stage == "start" else round(base_start, 1)
            stop_val = val if payload.stage == "stop" else None
            delta = round(max(0.0, stop_val - start_val), 1) if stop_val is not None else None
            return {
                "accepted": True,
                "mode": "ocr",
                "needsManualInput": bool(ocr_res.get("needsManualInput")),
                "engine": ocr_res.get("engine"),
                "confidence": ocr_res.get("confidence", 0.0),
                "stage": payload.stage,
                "meterKind": payload.meter_kind,
                "unit": unit,
                "value": val,
                "startValue": start_val,
                "stopValue": stop_val,
                "delta": delta,
                "photoVerified": True,
                "warning": ocr_res.get("discrepancyWarning"),
                "reminder": ocr_res.get("reminder"),
            }
        return {
            "accepted": False,
            "mode": "manual_fallback",
            "needsManualInput": True,
            "ocrAvailable": bool(ocr_res.get("available")),
            "status": ocr_res.get("status", "manual_required"),
            "stage": payload.stage,
            "meterKind": payload.meter_kind,
            "unit": unit,
            "value": ocr_res.get("detectedValue"),
            "startValue": round(base_start, 1),
            "stopValue": None,
            "delta": None,
            "photoVerified": False,
            "warning": None,
            "reminder": ocr_res.get("reminder"),
        }

    # 3. Neither photo nor manual value supplied — remind politely without breaking flow
    return {
        "accepted": False,
        "mode": "manual_fallback",
        "needsManualInput": True,
        "stage": payload.stage,
        "meterKind": payload.meter_kind,
        "unit": unit,
        "value": None,
        "startValue": round(base_start, 1),
        "stopValue": None,
        "delta": None,
        "photoVerified": False,
        "warning": None,
        "reminder": (
            f"Загрузите фото счётчика ({'одометр' if payload.meter_kind == 'odometer' else 'моточасы'}) "
            f"или введите значение вручную в ячейку {payload.stage.upper()} "
            f"({'начало смены' if payload.stage == 'start' else 'конец смены'}). "
            f"Текущий START: {base_start:g} {unit}."
        ),
    }


@router.post("/shifts/submit", status_code=status.HTTP_201_CREATED)
async def submit_driver_bot_shift(
    payload: ShiftReportCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Submit a shift from the driver bot; omitted START inherits the previous shift's STOP."""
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
    created = await submit_shift_report(db, payload)
    return {
        "shift": created.model_dump(by_alias=True),
        "nextShiftStartHours": created.end_hours,
        "message": (
            f"Смена {created.shift_number} сохранена (START {created.start_hours:g} → STOP {created.end_hours:g} м/ч). "
            f"Для следующей смены START автоматически установлен в {created.end_hours:g} м/ч."
        ),
    }

