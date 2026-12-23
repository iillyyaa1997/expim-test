"""Operations entered by hand: receipts, sales with their expenses, returns; deleting them; reset."""

from __future__ import annotations

import sqlite3

from .db import MARKETPLACES, transaction
from .importer import import_dataset
from .ledger import BusinessRuleError, guarded_recompute, recompute, short_sales

EXPENSE_KINDS = ("commission", "logistics", "ads")


def _product(conn: sqlite3.Connection, product_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise BusinessRuleError("Такого товара нет в справочнике")
    return row


def add_receipt(conn: sqlite3.Connection, *, product_id: int, date: str, qty: int, unit_cost: int, doc_no: str | None) -> int:
    with transaction(conn):
        _product(conn, product_id)
        cur = conn.execute(
            "INSERT INTO receipts(product_id, date, qty, unit_cost, doc_no, source) VALUES (?, ?, ?, ?, ?, 'manual')",
            (product_id, date, qty, unit_cost, doc_no or None),
        )
        recompute(conn, [product_id])
        return int(cur.lastrowid)


def add_sale(
    conn: sqlite3.Connection,
    *,
    marketplace: str,
    product_id: int,
    date: str,
    qty: int,
    unit_price: int,
    expenses: dict[str, int],
    doc_no: str | None,
) -> int:
    if marketplace not in MARKETPLACES:
        raise BusinessRuleError("Площадка должна быть Ozon или WB")
    with transaction(conn):
        _product(conn, product_id)
        before = short_sales(conn, product_id)
        cur = conn.execute(
            "INSERT INTO sales(marketplace, product_id, date, qty, unit_price, doc_no, source) "
            "VALUES (?, ?, ?, ?, ?, ?, 'manual')",
            (marketplace, product_id, date, qty, unit_price, doc_no or None),
        )
        sale_id = int(cur.lastrowid)
        for kind in EXPENSE_KINDS:
            amount = expenses.get(kind) or 0
            if amount:
                conn.execute(
                    "INSERT INTO fin_operations(marketplace, product_id, sale_id, date, kind, amount, doc_no, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'manual')",
                    (marketplace, product_id, sale_id, date, kind, amount, doc_no or None),
                )
        guarded_recompute(conn, product_id, before, new_sale_id=sale_id)
        return sale_id


def add_return(conn: sqlite3.Connection, *, sale_id: int, date: str, qty: int) -> int:
    with transaction(conn):
        sale = conn.execute("SELECT * FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            raise BusinessRuleError("Такой продажи нет")
        if sale["source"] != "manual":
            raise BusinessRuleError(
                "Возвраты по продажам Ozon и WB приходят от площадки вместе с её данными. "
                "Если оформить такой возврат вручную, он задвоится, когда площадка его пришлёт"
            )
        if date < sale["date"]:
            raise BusinessRuleError("Возврат не может быть раньше продажи")
        returned = conn.execute("SELECT COALESCE(SUM(qty), 0) FROM returns WHERE sale_id = ?", (sale_id,)).fetchone()[0]
        left = sale["qty"] - returned
        if qty > left:
            raise BusinessRuleError(
                f"Можно вернуть не больше {left} шт: продано {sale['qty']}, уже вернули {returned}"
            )
        cur = conn.execute(
            "INSERT INTO returns(sale_id, date, qty, source) VALUES (?, ?, ?, 'manual')", (sale_id, date, qty)
        )
        recompute(conn, [sale["product_id"]])
        return int(cur.lastrowid)


def delete_manual(conn: sqlite3.Connection, kind: str, op_id: int) -> None:
    table = {"receipt": "receipts", "sale": "sales", "return": "returns"}.get(kind)
    if table is None:
        raise BusinessRuleError("Удалять можно поступления, продажи и возвраты")
    with transaction(conn):
        row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (op_id,)).fetchone()
        if row is None:
            raise BusinessRuleError("Такой операции нет")
        if row["source"] != "manual":
            raise BusinessRuleError("Удалять можно только операции, добавленные вручную: данные площадок меняет площадка")
        if kind == "return":
            product_id = conn.execute("SELECT product_id FROM sales WHERE id = ?", (row["sale_id"],)).fetchone()[0]
        else:
            product_id = row["product_id"]
        before = short_sales(conn, product_id)
        if kind == "sale":
            conn.execute("DELETE FROM fin_operations WHERE sale_id = ? AND source = 'manual'", (op_id,))
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (op_id,))
        guarded_recompute(conn, product_id, before)


def reset(conn: sqlite3.Connection) -> None:
    """Back to the test data from the task, in one transaction: everything is deleted and loaded again."""
    with transaction(conn):
        for table in ("fifo_allocations", "fin_operations", "returns", "sales", "receipts",
                      "product_listings", "products", "raw_payloads", "import_runs"):
            conn.execute(f"DELETE FROM {table}")
        import_dataset(conn, "base", own_transaction=False)
