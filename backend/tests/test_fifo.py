"""FIFO cost of goods sold, stock and its value — on the control numbers from the task."""

import pytest

from app import operations, reports
from app.ledger import BusinessRuleError

from .conftest import product_id, sale_id


def cogs_of_sale(conn, sid):
    return conn.execute(
        "SELECT SUM(qty * unit_cost) FROM fifo_allocations WHERE sale_id = ?", (sid,)
    ).fetchone()[0]


def lots_of_sale(conn, sid):
    return [
        (r["doc_no"], r["qty"], r["unit_cost"])
        for r in conn.execute(
            "SELECT rc.doc_no, a.qty, a.unit_cost FROM fifo_allocations a JOIN receipts rc ON rc.id = a.receipt_id "
            "WHERE a.sale_id = ? ORDER BY a.id",
            (sid,),
        )
    ]


def test_fifo_cost_per_sale_matches_control_numbers(conn):
    # Ozon, А: 1 шт из первой партии по 800 + 1 шт из второй по 1000 = 1800
    assert lots_of_sale(conn, sale_id(conn, "ozon", "A")) == [("PN-118", 1, 80000), ("PN-121", 1, 100000)]
    assert cogs_of_sale(conn, sale_id(conn, "ozon", "A")) == 180000
    assert cogs_of_sale(conn, sale_id(conn, "wb", "A")) == 100000
    assert cogs_of_sale(conn, sale_id(conn, "ozon", "B")) == 120000


def test_stock_value_and_reconciliation(conn):
    stock = reports.stock_summary(conn, "2026-12-31")
    by_product = {p["product"]: (p["qty"], p["value"]) for p in stock["products"]}
    assert by_product == {"Товар А": (1, 100000), "Товар Б": (3, 180000)}
    assert stock["value"] == 280000
    rec = reports.reconciliation(conn, "2026-12-31")
    assert (rec["purchased"], rec["cogs"], rec["stock"], rec["ok"]) == (680000, 400000, 280000, True)


def test_backdated_receipt_changes_cost_of_later_sales(conn):
    # Поступление задним числом, 02.12 по 500: продажа 05.12 на Ozon берёт его вместо партии 03.12
    operations.add_receipt(conn, product_id=product_id(conn, "A"), date="2026-12-02", qty=1, unit_cost=50000, doc_no="PN-119")
    assert cogs_of_sale(conn, sale_id(conn, "ozon", "A")) == 80000 + 50000
    assert cogs_of_sale(conn, sale_id(conn, "wb", "A")) == 100000
    rec = reports.reconciliation(conn, "2026-12-31")
    assert (rec["purchased"], rec["cogs"], rec["stock"], rec["ok"]) == (730000, 350000, 380000, True)


def test_sale_beyond_stock_is_rejected_and_nothing_is_saved(conn):
    count = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
    with pytest.raises(BusinessRuleError, match="на складе 3 шт «Товар Б», а в продаже 4 шт"):
        operations.add_sale(conn, marketplace="ozon", product_id=product_id(conn, "B"), date="2026-12-08",
                            qty=4, unit_price=120000, expenses={}, doc_no=None)
    assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == count
    assert cogs_of_sale(conn, sale_id(conn, "ozon", "B")) == 120000


def test_backdated_sale_that_would_starve_a_later_sale_is_rejected(conn):
    # 04.12 на складе 4 шт товара А, но 3 из них уже проданы 05–06.12
    with pytest.raises(BusinessRuleError, match="для продажи 05.12.2026 на Ozon"):
        operations.add_sale(conn, marketplace="wb", product_id=product_id(conn, "A"), date="2026-12-04",
                            qty=3, unit_price=150000, expenses={}, doc_no=None)
