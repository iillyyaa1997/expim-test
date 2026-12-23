"""Money and percentages: kopecks in the database, rubles at the edges."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def to_kop(value: Decimal | str | int | float) -> int:
    """Rubles (as received from a form or an API) -> integer kopecks."""
    amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(amount * 100)


def margin_pct(profit_kop: int, revenue_kop: int) -> float | None:
    """Profit as a share of revenue in percent, one decimal, half away from zero.

    Exact decimal arithmetic on kopecks; the SQL report computes the same with integer division,
    so the two never disagree. No margin when revenue is zero or negative (returns only).
    """
    if revenue_kop <= 0:
        return None
    pct = Decimal(profit_kop) * 100 / Decimal(revenue_kop)
    return float(pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def rub(kop: int) -> str:
    """Kopecks -> '1 610' / '1 610,50' for texts produced by the backend."""
    sign = "−" if kop < 0 else ""
    kop = abs(kop)
    rubles, rest = divmod(kop, 100)
    text = f"{rubles:,}".replace(",", " ")
    if rest:
        text += f",{rest:02d}"
    return sign + text
