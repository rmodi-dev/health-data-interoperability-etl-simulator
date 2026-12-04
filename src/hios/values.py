"""Exact-decimal value utilities shared by the DQA gate and the curated layer."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def parse_reference_range(text: str | None) -> tuple[Decimal | None, Decimal | None]:
    """Parse a 'low-high' range into exact Decimals.

    Deliberately narrow: handles the '12.0-16.0' shape the synthetic generator
    emits. Negative bounds and '<x' / '>x' forms are reported as unparseable
    rather than guessed at.
    """
    if not text:
        return (None, None)
    parts = text.strip().split("-")
    if len(parts) != 2:
        return (None, None)
    try:
        low = Decimal(parts[0].strip())
        high = Decimal(parts[1].strip())
    except InvalidOperation:
        return (None, None)
    if low > high:
        return (None, None)
    return (low, high)


def expected_flag(value: Decimal, low: Decimal, high: Decimal) -> str:
    """The OBX-8 flag a value implies against its reference range."""
    if value < low:
        return "L"
    if value > high:
        return "H"
    return "N"
