"""Whole-ruble rounding and formatting utilities (без копеек).

Uses commercial ROUND_HALF_UP so 2.5 ₽ always rounds to 3 ₽ consistently
between PostgreSQL/FastAPI and JS Math.round() on the frontend.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
from typing import Optional


def round_rub(value: Optional[float | int | Decimal]) -> int:
    """Round any monetary amount in rubles to the nearest whole integer ruble."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return 0
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return 0
    return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_rub(value: Optional[float | int | Decimal], with_symbol: bool = True) -> str:
    """Format whole rubles with thin-style space grouping and no kopecks (e.g. '1 250 000 ₽')."""
    whole = round_rub(value)
    formatted = f"{whole:,}".replace(",", " ")
    return f"{formatted} ₽" if with_symbol else formatted
