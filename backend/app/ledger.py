"""FIFO cost of goods sold.

The allocation table is derived data: for a product it is deleted and rebuilt from receipts, sales and
returns in date order. Rebuilding is deterministic, so a receipt or a sale added back-dated, or a
marketplace correction for a past period, gives the same result as if the data had arrived in order.

Rules:
- a sale takes units from the earliest lots that are already received on the sale date;
- if there are not enough units, the rest is recorded without a lot (cost unknown) and shown as a warning;
- a return puts units back into the lots its sale took them from, starting from the lot taken last,
  at the same unit cost; the restored units are then sold again in FIFO order.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field


class BusinessRuleError(ValueError):
    """A write that would make the books wrong; the message is shown to the user as is."""


@dataclass
class _Lot:
    id: int
    date: str
    unit_cost: int
    remaining: int


@dataclass
class _Taken:
    lot: _Lot | None
    qty: int
    returned: int = 0


@dataclass
class _SaleState:
    parts: list[_Taken] = field(default_factory=list)


def recompute(conn: sqlite3.Connection, product_ids: Iterable[int] | None = None) -> dict[int, int]:
    """Rebuild FIFO for the products; returns, for every sale, how many units were in stock when it was taken."""
    if product_ids is None:
        product_ids = [row["id"] for row in conn.execute("SELECT id FROM products")]
    available: dict[int, int] = {}
    for product_id in sorted(set(product_ids)):
        available.update(_recompute_product(conn, product_id))
    return available


def _recompute_product(conn: sqlite3.Connection, product_id: int) -> dict[int, int]:
    conn.execute("DELETE FROM fifo_allocations WHERE product_id = ?", (product_id,))
    lots = [
        _Lot(row["id"], row["date"], row["unit_cost"], row["qty"])
        for row in conn.execute(
            "SELECT id, date, qty, unit_cost FROM receipts WHERE product_id = ? ORDER BY date, id",
            (product_id,),
        )
    ]
    # (date, order within the day, id, kind, qty, sale_id). Within one day: returns of earlier sales first
    # (the units are back on the shelf that morning), then sales, then returns of sales made the same day
    # (a return can never come before the sale it refers to)
    events: list[tuple[str, int, int, str, int, int | None]] = []
    for row in conn.execute("SELECT id, date, qty FROM sales WHERE product_id = ?", (product_id,)):
        events.append((row["date"], 1, row["id"], "sale", row["qty"], None))
    for row in conn.execute(
        "SELECT r.id, r.date, r.qty, r.sale_id, s.date AS sale_date FROM returns r JOIN sales s ON s.id = r.sale_id "
        "WHERE s.product_id = ?",
        (product_id,),
    ):
        order = 0 if row["sale_date"] < row["date"] else 2
        events.append((row["date"], order, row["id"], "return", row["qty"], row["sale_id"]))
    events.sort()

    sales: dict[int, _SaleState] = {}
    available: dict[int, int] = {}
    rows: list[tuple] = []
    for date, _, event_id, kind, qty, sale_id in events:
        if kind == "sale":
            state = _SaleState()
            available[event_id] = sum(lot.remaining for lot in lots if lot.date <= date)
            need = qty
            for lot in lots:
                if need == 0 or lot.date > date:
                    break
                if lot.remaining == 0:
                    continue
                take = min(need, lot.remaining)
                lot.remaining -= take
                need -= take
                state.parts.append(_Taken(lot, take))
                rows.append((product_id, event_id, None, lot.id, date, take, lot.unit_cost))
            if need:
                state.parts.append(_Taken(None, need))
                rows.append((product_id, event_id, None, None, date, need, None))
            sales[event_id] = state
        else:
            state = sales.get(sale_id)  # type: ignore[arg-type]
            if state is None:
                continue  # return dated before its sale: rejected on write, skipped on import
            need = qty
            for part in reversed(state.parts):
                if need == 0:
                    break
                give = min(need, part.qty - part.returned)
                if give <= 0:
                    continue
                part.returned += give
                need -= give
                if part.lot is not None:
                    part.lot.remaining += give
                rows.append(
                    (
                        product_id,
                        None,
                        event_id,
                        part.lot.id if part.lot else None,
                        date,
                        give,
                        part.lot.unit_cost if part.lot else None,
                    )
                )
    conn.executemany(
        "INSERT INTO fifo_allocations(product_id, sale_id, return_id, receipt_id, date, qty, unit_cost) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return available


def short_sales(conn: sqlite3.Connection, product_id: int) -> dict[int, int]:
    """Sales of the product that did not find enough stock: sale_id -> units without a lot."""
    return {
        row["sale_id"]: row["qty"]
        for row in conn.execute(
            "SELECT sale_id, SUM(qty) AS qty FROM fifo_allocations "
            "WHERE product_id = ? AND sale_id IS NOT NULL AND receipt_id IS NULL GROUP BY sale_id",
            (product_id,),
        )
    }


def guarded_recompute(conn: sqlite3.Connection, product_id: int, before: dict[int, int], new_sale_id: int | None = None) -> None:
    """Recompute and refuse the write if it leaves any sale without stock that had stock before.

    Must run inside a transaction: raising BusinessRuleError rolls the write back.
    """
    available = recompute(conn, [product_id])
    after = short_sales(conn, product_id)
    worse = {sid: qty for sid, qty in after.items() if qty > before.get(sid, 0)}
    if not worse:
        return
    name = conn.execute("SELECT name FROM products WHERE id = ?", (product_id,)).fetchone()["name"]
    if new_sale_id is not None and new_sale_id in worse:
        sale = conn.execute("SELECT date, qty FROM sales WHERE id = ?", (new_sale_id,)).fetchone()
        raise BusinessRuleError(
            f"Не хватает товара: на {_ru_date(sale['date'])} на складе {available[new_sale_id]} шт «{name}», "
            f"а в продаже {sale['qty']} шт"
        )
    first = conn.execute(
        f"SELECT s.date, s.marketplace, s.qty FROM sales s WHERE s.id IN ({','.join('?' * len(worse))}) "
        "ORDER BY s.date, s.id LIMIT 1",
        list(worse),
    ).fetchone()
    mp = {"ozon": "Ozon", "wb": "WB"}.get(first["marketplace"], first["marketplace"])
    raise BusinessRuleError(
        f"После этого изменения не хватит товара «{name}» для продажи {_ru_date(first['date'])} на {mp}: "
        "эти штуки уже проданы"
    )


def _ru_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


def check_invariants(conn: sqlite3.Connection) -> list[str]:
    """Self-checks of the books. Empty list = everything is consistent; shown on the screen otherwise."""
    problems: list[str] = []
    for r in conn.execute(
        """
        SELECT s.id, s.date, s.qty, COALESCE(SUM(a.qty), 0) AS allocated
        FROM sales s LEFT JOIN fifo_allocations a ON a.sale_id = s.id
        GROUP BY s.id HAVING allocated <> s.qty
        """
    ):
        problems.append(f"продажа {_ru_date(r['date'])}: списано {r['allocated']} шт из {r['qty']}")
    for r in conn.execute(
        """
        SELECT rt.id, rt.date, rt.qty, COALESCE(SUM(a.qty), 0) AS allocated
        FROM returns rt LEFT JOIN fifo_allocations a ON a.return_id = rt.id
        GROUP BY rt.id HAVING allocated <> rt.qty
        """
    ):
        problems.append(f"возврат {_ru_date(r['date'])}: вернулось на склад {r['allocated']} шт из {r['qty']}")
    for r in conn.execute(
        """
        SELECT a.id FROM fifo_allocations a
        LEFT JOIN returns rt ON rt.id = a.return_id
        JOIN sales s ON s.id = COALESCE(a.sale_id, rt.sale_id)
        LEFT JOIN receipts rc ON rc.id = a.receipt_id
        WHERE a.product_id <> s.product_id OR (rc.id IS NOT NULL AND rc.product_id <> s.product_id)
        LIMIT 5
        """
    ):
        problems.append(f"списание {r['id']}: партия или продажа относятся к другому товару")
    for r in conn.execute(
        """
        SELECT rc.id, rc.date, rc.qty,
               COALESCE(SUM(CASE WHEN a.sale_id IS NOT NULL THEN a.qty ELSE -a.qty END), 0) AS used
        FROM receipts rc LEFT JOIN fifo_allocations a ON a.receipt_id = rc.id
        GROUP BY rc.id HAVING used > rc.qty OR used < 0
        """
    ):
        problems.append(f"партия от {_ru_date(r['date'])}: списано {r['used']} шт из {r['qty']}")
    return problems
