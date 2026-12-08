"""Unit tests for commercial whole-ruble rounding (ROUND_HALF_UP), formatting, and VAT."""

from __future__ import annotations

import math

import pytest

from app.core.money import format_rub, round_rub


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0),
        (0.0, 0),
        (None, 0),
        (False, 0),
        (True, 0),
        (float("nan"), 0),
        (float("inf"), 0),
        (float("-inf"), 0),
        (2.5, 3),  # Commercial ROUND_HALF_UP (matches JS Math.round)
        (3.5, 4),
        (1234.49, 1234),
        (1234.5, 1235),
        (-2.5, -3),
        (-1234.49, -1234),
        ("4500.50", 4501),
        ("12000", 12000),
        (120000 * 20 / 120, 20000),
        (100000 * 20 / 120, 16667),
    ],
)
def test_round_rub_commercial_half_up(raw, expected: int) -> None:
    result = round_rub(raw)
    assert isinstance(result, int)
    assert result == expected


def test_format_rub_no_kopecks() -> None:
    assert format_rub(1250000.6) == "1 250 001 ₽"
    assert format_rub(1000, with_symbol=False) == "1 000"
    assert format_rub(0) == "0 ₽"
    assert format_rub(-5000.5) == "-5 001 ₽"
    assert "," not in format_rub(987654.32)
    assert "." not in format_rub(987654.32)


def test_vat_ooo_vs_ip_whole_rubles() -> None:
    enums = pytest.importorskip("app.models.enums")
    closing_svc = pytest.importorskip("app.services.closing_docs_service")

    ooo_vat_exact = closing_svc.calculate_vat(120000.0, enums.AccountingSubjectEnum.ooo_specialtech)
    assert ooo_vat_exact == 20000.0
    assert math.isclose(ooo_vat_exact, round(ooo_vat_exact))

    ooo_vat_rounded = closing_svc.calculate_vat(100000.0, enums.AccountingSubjectEnum.ooo_specialtech)
    assert ooo_vat_rounded == 16667.0

    ip_vat = closing_svc.calculate_vat(120000.0, enums.AccountingSubjectEnum.ip_specialtechnica)
    assert ip_vat == 0.0
