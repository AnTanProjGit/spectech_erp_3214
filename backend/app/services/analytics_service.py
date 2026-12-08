from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import round_rub
from app.models.branch import Branch
from app.models.enums import EquipmentStatusEnum
from app.models.fleet import Equipment
from app.schemas.base import BranchOverheadCategory
from app.schemas.crm_erp import BranchPeriodFinancials, ConsolidatedBranchSummary
from app.schemas.fleet import EquipmentResponse


def serialize_equipment(eq: Equipment) -> EquipmentResponse:
    revenue = float(round_rub(eq.revenue_month))
    fuel = float(round_rub(eq.fuel_cost_month))
    salary = float(round_rub(eq.driver_salary_month))
    repair = float(round_rub(eq.repair_cost_month))
    transport = float(round_rub(eq.transport_cost_month))
    subcontract = float(round_rub(eq.subcontract_cost_month))
    overheads = float(round_rub(eq.overheads_allocated))
    direct = float(round_rub(fuel + salary + repair + transport + subcontract))
    profit = float(round_rub(revenue - direct - overheads))
    margin = round(profit / revenue * 100.0, 1) if revenue > 0 else 0.0
    return EquipmentResponse(
        id=eq.id,
        branch_id=eq.branch_id,
        inventory_number=eq.inventory_number,
        name=eq.name,
        type=eq.equipment_type.value,
        brand=eq.brand,
        plate_number=eq.plate_number,
        vin=eq.vin,
        year=eq.year,
        owner=eq.owner,
        purchase_price=float(round_rub(eq.purchase_price)),
        current_value=float(round_rub(eq.current_value)),
        hourly_rate=float(round_rub(eq.hourly_rate)),
        fuel_rate_hour=round(float(eq.fuel_rate_hour or 0.0), 2),
        specs=eq.specs or {},
        notes=eq.notes,
        status=eq.status.value,
        assigned_site=eq.assigned_site,
        assigned_operator=eq.assigned_operator,
        current_hours=round(float(eq.current_hours or 0.0), 1),
        month_hours=round(float(eq.month_hours or 0.0), 1),
        mileage_km_month=round(float(eq.mileage_km_month or 0.0), 1) if eq.mileage_km_month is not None else None,
        trips_month=eq.trips_month,
        revenue_month=revenue,
        fuel_cost_month=fuel,
        driver_salary_month=salary,
        repair_cost_month=repair,
        transport_cost_month=transport,
        subcontract_cost_month=subcontract,
        overheads_allocated=overheads,
        direct_costs_month=direct,
        operating_profit_month=profit,
        margin_percent=margin,
        downtime_hours_month=round(float(eq.downtime_hours_month or 0.0), 1),
        next_maintenance_in_hours=round(float(eq.next_maintenance_in_hours or 0.0), 1),
        created_at=eq.created_at,
    )


async def build_consolidated_summary(
    db: AsyncSession,
    period_label: str = "Текущий месяц",
    months_multiplier: int = 1,
) -> ConsolidatedBranchSummary:
    branches = (await db.execute(select(Branch))).scalars().all()
    equipments = (await db.execute(select(Equipment))).scalars().all()

    eq_by_branch: Dict[str, List[Equipment]] = {}
    for eq in equipments:
        eq_by_branch.setdefault(eq.branch_id, []).append(eq)

    mult = float(max(1, months_multiplier))
    rows: List[BranchPeriodFinancials] = []
    total_revenue_all = 0
    total_op_profit_all = 0

    for br in branches:
        br_eq = eq_by_branch.get(br.id, [])
        eq_cnt = len(br_eq)
        rented_cnt = sum(1 for e in br_eq if e.status == EquipmentStatusEnum.rented)
        hours = round(sum((float(e.month_hours or 0.0) for e in br_eq), 0.0) * mult, 1)
        downtime = round(sum((float(e.downtime_hours_month or 0.0) for e in br_eq), 0.0) * mult, 1)
        mileage = round(sum((float(e.mileage_km_month or 0.0) for e in br_eq), 0.0) * mult, 1)
        trips = sum((int(e.trips_month or 0) for e in br_eq)) * max(1, months_multiplier)

        # Все денежные агрегаты — строго целые рубли (без копеек)
        revenue = round_rub(sum((float(e.revenue_month or 0.0) for e in br_eq), 0.0) * mult)
        fuel = round_rub(sum((float(e.fuel_cost_month or 0.0) for e in br_eq), 0.0) * mult)
        salary = round_rub(sum((float(e.driver_salary_month or 0.0) for e in br_eq), 0.0) * mult)
        repair = round_rub(sum((float(e.repair_cost_month or 0.0) for e in br_eq), 0.0) * mult)
        transport = round_rub(sum((float(e.transport_cost_month or 0.0) for e in br_eq), 0.0) * mult)
        subcontract = round_rub(sum((float(e.subcontract_cost_month or 0.0) for e in br_eq), 0.0) * mult)
        direct = fuel + salary + repair + transport + subcontract
        eq_ovh = round_rub(sum((float(e.overheads_allocated or 0.0) for e in br_eq), 0.0) * mult)

        fixed_by_cat_int: Dict[BranchOverheadCategory, int] = {
            cat: 0 for cat in BranchOverheadCategory
        }
        for fo in br.fixed_overheads or []:
            if not fo.hidden:
                cat = BranchOverheadCategory(fo.category.value)
                fixed_by_cat_int[cat] += round_rub(float(fo.monthly_amount_rub or 0.0) * mult)

        fixed_by_cat: Dict[BranchOverheadCategory, float] = {
            cat: float(val) for cat, val in fixed_by_cat_int.items()
        }
        fixed_total = sum(fixed_by_cat_int.values())
        total_ovh = fixed_total + eq_ovh
        total_exp = direct + total_ovh
        gross_profit = revenue - direct
        op_profit = revenue - direct - total_ovh
        util_pct = round((rented_cnt / eq_cnt * 100.0), 1) if eq_cnt else 0.0
        gross_margin = round(gross_profit / revenue * 100.0, 1) if revenue > 0 else 0.0
        op_margin = round(op_profit / revenue * 100.0, 1) if revenue > 0 else 0.0

        total_revenue_all += revenue
        total_op_profit_all += op_profit

        rows.append(
            BranchPeriodFinancials(
                branch_id=br.id,
                branch_code=br.code,
                branch_name=br.name,
                equipment_count=eq_cnt,
                rented_count=rented_cnt,
                hours=hours,
                downtime_hours=downtime,
                utilization_pct=util_pct,
                mileage_km=mileage,
                trips_count=trips,
                revenue=float(revenue),
                fuel_cost=float(fuel),
                salary_cost=float(salary),
                repair_cost=float(repair),
                transport_cost=float(transport),
                subcontract_cost=float(subcontract),
                direct_costs=float(direct),
                fixed_overheads_total=float(fixed_total),
                fixed_by_category=fixed_by_cat,
                equipment_overheads=float(eq_ovh),
                total_overheads=float(total_ovh),
                total_expenses=float(total_exp),
                gross_profit=float(gross_profit),
                gross_margin_pct=gross_margin,
                operating_profit=float(op_profit),
                operating_margin_pct=op_margin,
                revenue_share_pct=0.0,
                profit_share_pct=0.0,
                profit_per_unit=float(round_rub(op_profit / eq_cnt)) if eq_cnt else 0.0,
                revenue_per_hour=float(round_rub(revenue / hours)) if hours > 0 else 0.0,
                total_cost_per_hour=float(round_rub(total_exp / hours)) if hours > 0 else 0.0,
                direct_cost_per_hour=float(round_rub(direct / hours)) if hours > 0 else 0.0,
            )
        )

    for row in rows:
        row.revenue_share_pct = (
            round(row.revenue / total_revenue_all * 100.0, 1)
            if total_revenue_all > 0
            else 0.0
        )
        row.profit_share_pct = (
            round(row.operating_profit / total_op_profit_all * 100.0, 1)
            if total_op_profit_all != 0
            else 0.0
        )

    tot_eq = sum(r.equipment_count for r in rows)
    tot_rented = sum(r.rented_count for r in rows)
    tot_hours = round(sum((r.hours for r in rows), 0.0), 1)
    tot_fuel = sum(round_rub(r.fuel_cost) for r in rows)
    tot_salary = sum(round_rub(r.salary_cost) for r in rows)
    tot_repair = sum(round_rub(r.repair_cost) for r in rows)
    tot_transport = sum(round_rub(r.transport_cost) for r in rows)
    tot_subcontract = sum(round_rub(r.subcontract_cost) for r in rows)
    tot_rev = sum(round_rub(r.revenue) for r in rows)
    tot_direct = tot_fuel + tot_salary + tot_repair + tot_transport + tot_subcontract
    tot_fixed_cat = {
        cat: float(sum(round_rub(r.fixed_by_category[cat]) for r in rows))
        for cat in BranchOverheadCategory
    }
    tot_fixed = sum(round_rub(v) for v in tot_fixed_cat.values())
    tot_eq_ovh = sum(round_rub(r.equipment_overheads) for r in rows)
    tot_ovh = tot_fixed + tot_eq_ovh
    tot_exp = tot_direct + tot_ovh
    tot_gross = tot_rev - tot_direct
    tot_op = tot_rev - tot_exp

    totals = BranchPeriodFinancials(
        branch_id="all",
        branch_code="ALL",
        branch_name="Все участки",
        equipment_count=tot_eq,
        rented_count=tot_rented,
        hours=tot_hours,
        downtime_hours=round(sum((r.downtime_hours for r in rows), 0.0), 1),
        utilization_pct=round((tot_rented / tot_eq * 100.0), 1) if tot_eq else 0.0,
        mileage_km=round(sum((r.mileage_km for r in rows), 0.0), 1),
        trips_count=sum(r.trips_count for r in rows),
        revenue=float(tot_rev),
        fuel_cost=float(tot_fuel),
        salary_cost=float(tot_salary),
        repair_cost=float(tot_repair),
        transport_cost=float(tot_transport),
        subcontract_cost=float(tot_subcontract),
        direct_costs=float(tot_direct),
        fixed_overheads_total=float(tot_fixed),
        fixed_by_category=tot_fixed_cat,
        equipment_overheads=float(tot_eq_ovh),
        total_overheads=float(tot_ovh),
        total_expenses=float(tot_exp),
        gross_profit=float(tot_gross),
        gross_margin_pct=round(tot_gross / tot_rev * 100.0, 1) if tot_rev > 0 else 0.0,
        operating_profit=float(tot_op),
        operating_margin_pct=round(tot_op / tot_rev * 100.0, 1) if tot_rev > 0 else 0.0,
        revenue_share_pct=100.0 if tot_rev > 0 else 0.0,
        profit_share_pct=100.0 if tot_op != 0 else 0.0,
        profit_per_unit=float(round_rub(tot_op / tot_eq)) if tot_eq else 0.0,
        revenue_per_hour=float(round_rub(tot_rev / tot_hours)) if tot_hours > 0 else 0.0,
        total_cost_per_hour=float(round_rub(tot_exp / tot_hours)) if tot_hours > 0 else 0.0,
        direct_cost_per_hour=float(round_rub(tot_direct / tot_hours)) if tot_hours > 0 else 0.0,
    )
    return ConsolidatedBranchSummary(
        period_label=period_label,
        active_months_count=months_multiplier,
        branch_rows=rows,
        totals=totals,
    )
