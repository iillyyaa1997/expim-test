"""Marketplace data loaded again adds nothing; a change in a past period is recalculated."""

import json

from app import reports
from app.importer import import_dataset

from .conftest import DEC, assert_books_consistent, pair


def counts(conn):
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("receipts", "sales", "returns", "fin_operations"))


def test_loading_the_same_data_again_adds_nothing(conn):
    before = counts(conn)
    res = import_dataset(conn, "base")
    assert (res.added, res.updated, res.unmapped) == (0, 0, 0)
    # 3 поступления, 2 отправления и 2 финансовые операции Ozon, 2 отчёта о рекламе, 3 записи WB
    assert res.unchanged == 12
    assert counts(conn) == before
    assert reports.summary(conn, *DEC)["totals"]["profit"] == 161000


def test_backdated_marketplace_change_is_recalculated(conn):
    res = import_dataset(conn, "updated")
    # пересчитанная комиссия — изменённая запись; возврат и операция по нему — новые
    assert (res.added, res.updated, res.unmapped) == (2, 1, 0)
    t = reports.summary(conn, *DEC)["totals"]
    assert (t["revenue"], t["cogs"], t["expenses"], t["profit"], t["margin"]) == (540000, 300000, 126500, 113500, 21.0)
    row = pair(reports.summary(conn, *DEC), "ozon", "Товар А")
    assert (row["commission"], row["profit"]) == (34500 - 15000, 17500)
    again = import_dataset(conn, "updated")
    assert (again.added, again.updated) == (0, 0)
    assert_books_consistent(conn)


def copy_fixtures(tmp_path):
    import shutil

    from app.importer import FIXTURES

    root = tmp_path / "fixtures"
    shutil.copytree(FIXTURES / "base", root)
    return root


def edit(path, fn):
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_receipt_moved_to_another_product_recalculates_both(conn, tmp_path):
    root = copy_fixtures(tmp_path)
    edit(root / "purchases.json", lambda d: d["receipts"][1].update(sku="B"))  # PN-121 теперь товар Б
    res = import_dataset(conn, "fix", roots=[root])
    assert res.updated == 1
    s = reports.summary(conn, *DEC)
    # у А осталась одна партия на 1 шт, а продано 3: 2 шт без себестоимости, с предупреждением
    assert pair(s, "ozon", "Товар А")["qty_without_cost"] == 1
    assert pair(s, "wb", "Товар А")["qty_without_cost"] == 1
    assert any("Продано больше, чем поступило" in w["text"] for w in s["warnings"])
    assert s["reconciliation"]["ok"]
    assert_books_consistent(conn)


def test_listing_moved_to_another_product_moves_its_operations(conn, tmp_path):
    root = copy_fixtures(tmp_path)

    def move(d):  # карточку WB 2231457 по ошибке завели на товар А, теперь она — товар Б
        d["products"][0]["listings"].pop("wb")
        d["products"][1]["listings"]["wb"] = {"nmId": 2231457, "supplierArticle": "B-002"}

    edit(root / "products.json", move)
    import_dataset(conn, "fix", roots=[root])
    s = reports.summary(conn, *DEC)
    assert pair(s, "wb", "Товар Б")["cogs"] == 60000
    assert pair(s, "wb", "Товар Б")["expenses"] == 30000
    assert {p["product"]: p["value"] for p in s["stock"]["products"]} == {"Товар А": 200000, "Товар Б": 120000}
    assert s["reconciliation"]["ok"]
    assert_books_consistent(conn)


def test_wb_returns_that_do_not_fit_the_sale_are_not_loaded(conn, tmp_path):
    root = copy_fixtures(tmp_path)
    sale = json.loads((root / "wb" / "sales.json").read_text(encoding="utf-8"))["rows"][0]

    def add_returns(d):
        for sale_id, date in (("R1", "2026-12-08T10:00:00"), ("R2", "2026-12-09T10:00:00"), ("R3", "2026-12-01T10:00:00")):
            d["rows"].append({**sale, "saleID": sale_id, "date": date})

    edit(root / "wb" / "sales.json", add_returns)
    res = import_dataset(conn, "fix", roots=[root])
    assert conn.execute("SELECT COUNT(*) FROM returns").fetchone()[0] == 1  # только R1
    assert res.unmapped == 2
    assert reports.summary(conn, *DEC)["totals"]["profit"] == 161000 - 150000 + 100000
    assert_books_consistent(conn)


def test_ozon_operation_for_several_products_is_split_by_revenue(conn, tmp_path):
    root = copy_fixtures(tmp_path)

    def two_products(d):  # отправление А дополнили 1 шт Б по 1000
        d["result"][0]["products"].append(
            {"sku": 1452299, "offer_id": "B-002", "name": "Товар Б", "quantity": 1, "price": "1000.0000"})

    def finance(d):
        op = d["result"]["operations"][0]
        op["items"].append({"name": "Товар Б", "sku": 1452299})
        op["accruals_for_sale"] = 4000
        op["sale_commission"] = -401  # 300,75 и 100,25 по выручке 3000 : 1000 → в копейках 30075 и 10025

    edit(root / "ozon" / "postings.json", two_products)
    edit(root / "ozon" / "finance.json", finance)
    import_dataset(conn, "fix", roots=[root])
    s = reports.summary(conn, *DEC)
    assert pair(s, "ozon", "Товар А")["commission"] == 30075
    assert pair(s, "ozon", "Товар Б")["commission"] == 24000 + 10025
    assert s["totals"]["commission"] == 69000 - 30000 + 40100
    assert_books_consistent(conn)


def test_repeated_items_and_services_do_not_break_the_import(conn, tmp_path):
    root = copy_fixtures(tmp_path)

    def finance(d):
        op = d["result"]["operations"][0]
        op["items"].append(dict(op["items"][0]))  # тот же товар второй раз
        op["services"].append(dict(op["services"][0]))  # та же услуга второй раз: логистика 200
        op["accruals_for_sale"] = 4400

    def posting(d):  # тот же товар второй строкой, по другой цене
        d["result"][0]["products"].append({**d["result"][0]["products"][0], "quantity": 1, "price": "1400.0000"})

    edit(root / "ozon" / "finance.json", finance)
    edit(root / "ozon" / "postings.json", posting)
    res = import_dataset(conn, "fix", roots=[root])
    assert res.warnings == []
    row = pair(reports.summary(conn, *DEC), "ozon", "Товар А")
    assert (row["revenue"], row["commission"], row["logistics"]) == (440000, 30000, 20000)
    assert_books_consistent(conn)


def test_charges_are_split_again_when_a_posting_line_arrives_later(conn, tmp_path):
    root = copy_fixtures(tmp_path)

    def finance(d):
        op = d["result"]["operations"][0]
        op["items"].append({"name": "Товар Б", "sku": 1452299})
        op.update(sale_commission=-400, accruals_for_sale=4000)

    edit(root / "ozon" / "finance.json", finance)
    import_dataset(conn, "fix", roots=[root])
    edit(root / "ozon" / "postings.json", lambda d: d["result"][0]["products"].append(
        {"sku": 1452299, "offer_id": "B-002", "name": "Товар Б", "quantity": 1, "price": "1000.0000"}))
    import_dataset(conn, "fix", roots=[root])
    s = reports.summary(conn, *DEC)
    assert pair(s, "ozon", "Товар А")["commission"] == 30000
    assert pair(s, "ozon", "Товар Б")["commission"] == 24000 + 10000
