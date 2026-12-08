from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas.timesheets import ShiftReportCreate


def _payload(**overrides):
    payload = {
        "branchId": "branch-hq",
        "equipmentId": "eq-1",
        "operatorName": "Тестов Тест",
        "siteName": "Тестовый объект",
        "date": date.today().isoformat(),
        "endHours": 108.0,
    }
    payload.update(overrides)
    return payload


def test_shift_financial_defaults_are_zero():
    payload = ShiftReportCreate.model_validate(_payload())

    assert payload.fuel_liters_added == 0.0
    assert payload.payment_amount_rub == 0.0


def test_fuel_liters_do_not_set_payment_amount():
    payload = ShiftReportCreate.model_validate(
        _payload(fuelLitersAdded=170)
    )
    assert payload.fuel_liters_added == 170.0
    assert payload.payment_amount_rub == 0.0


def test_explicit_payment_amount_is_independent_of_liters():
    payload = ShiftReportCreate.model_validate(
        _payload(fuelLitersAdded=170, paymentAmountRub=12345)
    )
    assert payload.fuel_liters_added == 170.0
    assert payload.payment_amount_rub == 12345.0


@pytest.mark.parametrize(
    "field",
    ["startHours", "endHours", "downtimeHours", "mileageKm", "fuelLitersAdded", "paymentAmountRub"],
)
def test_shift_rejects_negative_and_non_finite_numeric_cells(field):
    payload = _payload()
    payload[field] = -1
    with pytest.raises(ValidationError):
        ShiftReportCreate.model_validate(payload)

    payload[field] = float("inf")
    with pytest.raises(ValidationError):
        ShiftReportCreate.model_validate(payload)
