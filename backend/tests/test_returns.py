"""Returns: units go back into the lot they were taken from, at its cost, in the period of the return."""

import pytest

from app import operations, reports
from app.importer import import_dataset
from app.ledger import BusinessRuleError

from .conftest import DEC, assert_books_consistent, pair, product_id, sale_id


def manual_sale(conn, sku, date, qty, price=150000, marketplace="ozon"):
    return operations.add_sale(conn, marketplace=marketplace, product_id=product_id(conn, sku), date=date,
                               qty=qty, unit_price=price, expenses={}, doc_no=None)


def test_marketplace_return_puts_unit_back_into_its_lot(conn):
    # Ozon прислал возврат 1 шт по продаже 05.12, которая забрала 1 шт из PN-118 по 800 и 1 шт из PN-121 по 1000
    import_dataset(conn, "updated")
    back = conn.execute(
        "SELECT rc.doc_no, a.qty, a.unit_cost FROM fifo_allocations a JOIN receipts rc ON rc.id = a.receipt_id "
        "WHERE a.return_id IS NOT NULL"
    ).fetchall()
    assert [tuple(r) for r in back] == [("PN-121", 1, 100000)]
    s = reports.summary(conn, *DEC)
    row = pair(s, "ozon", "Товар А")
    assert (row["revenue"], row["cogs"], row["qty"]) == (150000, 80000, 1)
    assert {p["product"]: (p["qty"], p["value"]) for p in s["stock"]["products"]}["Товар А"] == (2, 200000)
    assert s["reconciliation"]["ok"]
    assert_books_consistent(conn)


def test_manual_return_of_a_manual_sale(conn):
    sid = manual_sale(conn, "B", "2026-12-08", 2, price=130000)  # 2 шт из партии PN-124 по 600
    operations.add_return(conn, sale_id=sid, date="2026-12-09", qty=1)
    s = reports.summary(conn, *DEC)
    assert s["totals"]["revenue"] == 690000 + 130000
    assert s["totals"]["cogs"] == 400000 + 60000
    assert {p["product"]: p["qty"] for p in s["stock"]["products"]}["Товар Б"] == 2
    assert_books_consistent(conn)


def test_return_is_counted_in_its_own_period(conn):
    sid = manual_sale(conn, "A", "2026-12-10", 1)  # последняя штука А, партия PN-121 по 1000
    operations.add_return(conn, sale_id=sid, date="2027-01-10", qty=1)
    assert reports.summary(conn, *DEC)["totals"]["revenue"] == 690000 + 150000
    jan = reports.summary(conn, "2027-01-01", "2027-01-31")["totals"]
    assert (jan["revenue"], jan["cogs"], jan["margin"]) == (-150000, -100000, None)


def test_cannot_return_more_than_sold_or_before_the_sale(conn):
    sid = manual_sale(conn, "A", "2026-12-10", 1)
    with pytest.raises(BusinessRuleError, match="Можно вернуть не больше 1 шт"):
        operations.add_return(conn, sale_id=sid, date="2026-12-11", qty=2)
    with pytest.raises(BusinessRuleError, match="раньше продажи"):
        operations.add_return(conn, sale_id=sid, date="2026-12-09", qty=1)


def test_manual_return_of_a_marketplace_sale_is_refused(conn):
    # иначе он задвоится, когда возврат пришлёт площадка
    with pytest.raises(BusinessRuleError, match="приходят от площадки"):
        operations.add_return(conn, sale_id=sale_id(conn, "ozon", "A"), date="2026-12-09", qty=1)


def test_returned_unit_can_be_sold_the_same_day(conn):
    sid = manual_sale(conn, "B", "2026-12-08", 3)  # весь остаток Б
    operations.add_return(conn, sale_id=sid, date="2026-12-12", qty=1)
    manual_sale(conn, "B", "2026-12-12", 1)  # утром вернули — днём продали
    with pytest.raises(BusinessRuleError, match="на 12.12.2026 на складе 0 шт «Товар Б», а в продаже 1 шт"):
        manual_sale(conn, "B", "2026-12-12", 1)
    assert_books_consistent(conn)
