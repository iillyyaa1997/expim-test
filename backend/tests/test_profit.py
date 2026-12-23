"""Revenue, expenses, profit and margin by product and marketplace — on the control numbers from the task."""

from app import reports

from .conftest import DEC, pair


def test_totals_match_control_numbers(conn):
    t = reports.summary(conn, *DEC)["totals"]
    assert (t["revenue"], t["cogs"], t["expenses"], t["profit"], t["margin"]) == (690000, 400000, 129000, 161000, 23.3)
    assert (t["commission"], t["logistics"], t["ads"]) == (69000, 27000, 33000)


def test_profit_by_sale_product_and_marketplace(conn):
    s = reports.summary(conn, *DEC)
    assert (pair(s, "ozon", "Товар А")["profit"], pair(s, "ozon", "Товар А")["margin"]) == (65000, 21.7)
    assert (pair(s, "wb", "Товар А")["profit"], pair(s, "wb", "Товар А")["margin"]) == (20000, 13.3)
    assert (pair(s, "ozon", "Товар Б")["profit"], pair(s, "ozon", "Товар Б")["margin"]) == (76000, 31.7)
    products = {p["product"]: (p["profit"], p["margin"]) for p in s["products"]}
    assert products == {"Товар А": (85000, 18.9), "Товар Б": (76000, 31.7)}
    marketplaces = {m["marketplace"]: (m["profit"], m["margin"]) for m in s["marketplaces"]}
    assert marketplaces == {"ozon": (141000, 26.1), "wb": (20000, 13.3)}


def test_period_filter(conn):
    s = reports.summary(conn, "2026-12-05", "2026-12-05")
    t = s["totals"]
    assert (t["revenue"], t["cogs"], t["expenses"], t["profit"]) == (300000, 180000, 55000, 65000)
    # остатки — на конец периода: у товара А 2 шт из партии 03.12, у Б ещё вся партия
    assert s["stock"]["value"] == 2 * 100000 + 5 * 60000


def test_drill_down_lines_add_up_to_the_number(conn):
    pids = [p["id"] for p in reports.meta(conn)["products"]]
    for metric in ("profit", "revenue", "cogs", "expenses", "stock"):
        for pid in [None, *pids]:
            for mp in (None, "ozon", "wb"):
                if metric == "stock" and mp:
                    continue
                d = reports.drill(conn, metric, *DEC, product_id=pid, marketplace=mp)
                assert d["check"], (metric, pid, mp)
    d = reports.drill(conn, "profit", *DEC, product_id=pids[0], marketplace="ozon")
    assert d["value"] == 65000
    amounts = [[line["amount"] for line in g["lines"]] for g in d["groups"]]
    assert amounts == [[300000], [-80000, -100000], [-30000, -10000, -15000]]


def test_margin_in_the_sql_report_matches_the_code(conn):
    """300 products with random prices and commissions: the margin column of the SQL file and the
    margin computed in code (used for totals) round the same way, to a tenth."""
    import random

    from app.ledger import recompute
    from app.money import margin_pct

    rnd = random.Random(20261223)
    for i in range(300):
        pid = conn.execute("INSERT INTO products(sku, name) VALUES (?, ?)", (f"X{i}", f"Товар X{i}")).lastrowid
        conn.execute("INSERT INTO receipts(product_id, date, qty, unit_cost, source) VALUES (?, '2026-12-01', 1, ?, 'manual')",
                     (pid, rnd.randint(1, 200000)))
        conn.execute("INSERT INTO sales(marketplace, product_id, date, qty, unit_price, source) VALUES ('wb', ?, '2026-12-15', 1, ?, 'manual')",
                     (pid, rnd.randint(1, 300000)))
        conn.execute("INSERT INTO fin_operations(marketplace, product_id, date, kind, amount, source) VALUES ('wb', ?, '2026-12-15', 'commission', ?, 'manual')",
                     (pid, rnd.randint(0, 60000)))
    recompute(conn)
    rows = reports.profit_rows(conn, *DEC)
    assert len(rows) > 300
    for r in rows:
        assert r["margin_pct"] == margin_pct(r["profit"], r["revenue"]), r
    assert margin_pct(1, 2000) == 0.1 and margin_pct(-1, 2000) == -0.1  # половина — от нуля
    assert margin_pct(-500, -1000) is None  # в периоде одни возвраты: маржи нет
