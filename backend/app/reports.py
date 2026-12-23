"""Reports for the owner's screen and the drill-down «what this number is made of».

Numbers on the screen come from the SQL files in backend/sql; the drill-down lists the operations
behind a number with the same filters, so the lines always add up to the number shown.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from typing import Any

from .db import MARKETPLACES, load_sql
from .ledger import check_invariants
from .money import margin_pct, rub

ALL_FROM, ALL_TO = "0001-01-01", "9999-12-31"
KIND_LABELS = {"commission": "Комиссия", "logistics": "Логистика", "ads": "Реклама", "other": "Прочие расходы"}
METRIC_LABELS = {
    "profit": "Прибыль",
    "revenue": "Выручка",
    "cogs": "Себестоимость по FIFO",
    "expenses": "Расходы площадок",
    "stock": "Деньги в остатках",
}
MONEY_KEYS = ("revenue", "cogs", "commission", "logistics", "ads", "other", "expenses", "profit")


def _ru_date(iso: str) -> str:
    return f"{iso[8:10]}.{iso[5:7]}"


# ---- report queries ---------------------------------------------------------------------------

def profit_rows(conn: sqlite3.Connection, date_from: str, date_to: str) -> list[dict[str, Any]]:
    sql = load_sql("profit_by_product_marketplace.sql")
    return [dict(r) for r in conn.execute(sql, {"date_from": date_from, "date_to": date_to})]


def stock_lots(conn: sqlite3.Connection, as_of: str) -> list[dict[str, Any]]:
    sql = load_sql("stock_by_lot.sql")
    return [dict(r) for r in conn.execute(sql, {"as_of": as_of})]


def _total(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {k: sum(r[k] for r in rows) for k in MONEY_KEYS}
    out["qty"] = sum(r["qty"] for r in rows)
    out["qty_without_cost"] = sum(r["qty_without_cost"] for r in rows)
    out["margin"] = margin_pct(out["profit"], out["revenue"])
    return out


def _filter(rows: list[dict[str, Any]], product_id: int | None, marketplace: str | None) -> list[dict[str, Any]]:
    return [
        r for r in rows
        if (product_id is None or r["product_id"] == product_id)
        and (marketplace is None or r["marketplace"] == marketplace)
    ]


# ---- summary for the main screen --------------------------------------------------------------

def summary(conn: sqlite3.Connection, date_from: str, date_to: str) -> dict[str, Any]:
    rows = profit_rows(conn, date_from, date_to)
    totals = _total(rows)

    by_product: dict[int, list[dict[str, Any]]] = defaultdict(list)
    by_marketplace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        r["margin"] = r.pop("margin_pct")
        by_product[r["product_id"]].append(r)
        by_marketplace[r["marketplace"]].append(r)

    products = []
    for product_id, items in by_product.items():
        products.append({"product_id": product_id, "product": items[0]["product"], **_total(items),
                         "rows": sorted(items, key=lambda x: -x["profit"])})
    products.sort(key=lambda x: -x["profit"])

    marketplaces = []
    for code, items in by_marketplace.items():
        t = _total(items)
        t["expense_share"] = margin_pct(t["expenses"], t["revenue"])
        marketplaces.append({"marketplace": code, "name": MARKETPLACES[code], **t})
    marketplaces.sort(key=lambda x: -x["profit"])

    expense_kinds = [
        {"kind": k, "label": KIND_LABELS[k], "amount": totals[k],
         "share": margin_pct(totals[k], totals["expenses"]) if totals["expenses"] else None}
        for k in ("commission", "ads", "logistics", "other") if totals[k]
    ]
    expense_kinds.sort(key=lambda x: -x["amount"])

    return {
        "period": {"from": date_from, "to": date_to},
        "totals": totals,
        "products": products,
        "marketplaces": marketplaces,
        "expense_kinds": expense_kinds,
        "stock": stock_summary(conn, date_to),
        "reconciliation": reconciliation(conn, date_to),
        "warnings": warnings(conn, date_from, date_to),
        "last_import": last_import(conn),
    }


def stock_summary(conn: sqlite3.Connection, as_of: str, product_id: int | None = None) -> dict[str, Any]:
    items: dict[int, dict[str, Any]] = {}
    for lot in stock_lots(conn, as_of):
        if product_id is not None and lot["product_id"] != product_id:
            continue
        item = items.setdefault(lot["product_id"], {"product_id": lot["product_id"], "product": lot["product"],
                                                    "qty": 0, "value": 0, "lots": []})
        if lot["remaining"] > 0:
            item["qty"] += lot["remaining"]
            item["value"] += lot["remaining"] * lot["unit_cost"]
            item["lots"].append({**lot, "value": lot["remaining"] * lot["unit_cost"]})
    products = sorted(items.values(), key=lambda x: -x["value"])
    return {
        "as_of": as_of,
        "qty": sum(p["qty"] for p in products),
        "value": sum(p["value"] for p in products),
        "products": products,
    }


def reconciliation(conn: sqlite3.Connection, as_of: str, product_id: int | None = None) -> dict[str, Any]:
    """Everything bought = cost of everything sold + what is left in stock (on the date)."""
    cond, params = "date <= :d", {"d": as_of}
    if product_id is not None:
        cond += " AND product_id = :p"
        params["p"] = product_id
    purchased = conn.execute(f"SELECT COALESCE(SUM(qty * unit_cost), 0) FROM receipts WHERE {cond}", params).fetchone()[0]
    rows = _filter(profit_rows(conn, ALL_FROM, as_of), product_id, None)
    cogs = sum(r["cogs"] for r in rows)
    stock = stock_summary(conn, as_of, product_id)["value"]
    return {"as_of": as_of, "purchased": purchased, "cogs": cogs, "stock": stock, "ok": purchased == cogs + stock}


def warnings(conn: sqlite3.Connection, date_from: str, date_to: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = [
        {"level": "error", "text": f"Самопроверка учёта не прошла: {p}"} for p in check_invariants(conn)
    ]
    for r in conn.execute(
        """
        SELECT s.date, s.marketplace, p.name, SUM(a.qty) AS qty
        FROM fifo_allocations a JOIN sales s ON s.id = a.sale_id JOIN products p ON p.id = s.product_id
        WHERE a.receipt_id IS NULL AND s.date BETWEEN ? AND ?
        GROUP BY s.id ORDER BY s.date
        """,
        (date_from, date_to),
    ):
        out.append({
            "level": "error",
            "text": f"Продано больше, чем поступило: «{r['name']}», {MARKETPLACES[r['marketplace']]}, "
                    f"{_ru_date(r['date'])} — {r['qty']} шт без себестоимости. Не хватает поступления",
        })
    for r in conn.execute(
        """
        SELECT s.date, s.marketplace, s.doc_no, p.name
        FROM sales s JOIN products p ON p.id = s.product_id
        WHERE s.source <> 'manual' AND s.date BETWEEN ? AND ?
          AND NOT EXISTS (SELECT 1 FROM fin_operations f WHERE f.sale_id = s.id AND f.kind = 'commission')
        ORDER BY s.date
        """,
        (date_from, date_to),
    ):
        out.append({
            "level": "warning",
            "text": f"Нет начисления комиссии {MARKETPLACES[r['marketplace']]} по продаже {r['doc_no']} от "
                    f"{_ru_date(r['date'])} («{r['name']}»): прибыль пока может быть завышена",
        })
    run = last_import(conn)
    if run:
        for text in run["warnings"]:
            out.append({"level": "warning", "text": text})
    return out


def last_import(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM import_runs ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return {
        "at": row["started_at"], "dataset": row["dataset"], "added": row["added"], "updated": row["updated"],
        "unchanged": row["unchanged"], "unmapped": row["unmapped"],
        "warnings": json.loads(row["details"]).get("warnings", []),
    }


def all_time_totals(conn: sqlite3.Connection) -> dict[str, Any]:
    t = _total(profit_rows(conn, ALL_FROM, ALL_TO))
    t["stock"] = stock_summary(conn, ALL_TO)["value"]
    return t


# ---- drill-down -------------------------------------------------------------------------------

def drill(
    conn: sqlite3.Connection,
    metric: str,
    date_from: str,
    date_to: str,
    product_id: int | None = None,
    marketplace: str | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    if metric not in METRIC_LABELS:
        raise ValueError(f"unknown metric {metric!r}")
    scope = _scope_label(conn, product_id, marketplace, kind)
    if metric == "stock":
        return _drill_stock(conn, date_to, product_id, scope)

    rows = _filter(profit_rows(conn, date_from, date_to), product_id, marketplace)
    t = _total(rows)
    show_product, show_mp = product_id is None, marketplace is None
    groups: list[dict[str, Any]] = []
    notes: list[str] = []

    if metric in ("profit", "revenue"):
        groups.append(_group("Выручка", _revenue_lines(conn, date_from, date_to, product_id, marketplace, show_product, show_mp)))
    if metric in ("profit", "cogs"):
        sign = -1 if metric == "profit" else 1
        lines, fifo_notes = _cogs_lines(conn, date_from, date_to, product_id, marketplace, show_product, show_mp, sign)
        groups.append(_group("Себестоимость по FIFO", lines))
        notes += fifo_notes
    if metric in ("profit", "expenses"):
        sign = -1 if metric == "profit" else 1
        title = "Расходы " + MARKETPLACES[marketplace] if marketplace else "Расходы площадок"
        if kind:
            title = KIND_LABELS[kind]
        groups.append(_group(title, _expense_lines(conn, date_from, date_to, product_id, marketplace, kind,
                                                   show_product, show_mp, sign)))

    if metric == "profit":
        value = t["profit"]
        formula = f"{_term(t['revenue'])} − {_term(t['cogs'])} − {_term(t['expenses'])} = {rub(t['profit'])}"
        subtitle = f"маржа {_pct(t['margin'])}" if t["margin"] is not None else ""
    elif metric == "revenue":
        value, formula, subtitle = t["revenue"], None, f"продано {t['qty']} шт"
    elif metric == "cogs":
        value, formula, subtitle = t["cogs"], None, ""
    else:
        value = t[kind] if kind else t["expenses"]
        formula = None
        subtitle = f"{_pct(margin_pct(value, t['revenue']))} от выручки" if t["revenue"] else ""

    return {
        "metric": metric,
        "title": f"{METRIC_LABELS[metric] if not (metric == 'expenses' and kind) else KIND_LABELS[kind]}: {scope}",
        "value": value,
        "subtitle": subtitle,
        "groups": [g for g in groups if g["lines"]],
        "formula": formula,
        "notes": notes,
        "check": sum(g["total"] for g in groups) == value,
    }


def _term(kop: int) -> str:
    return f"({rub(kop)})" if kop < 0 else rub(kop)


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%".replace(".", ",")


def _group(title: str, lines: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "lines": lines, "total": sum(line["amount"] or 0 for line in lines)}


def _scope_label(conn: sqlite3.Connection, product_id: int | None, marketplace: str | None, kind: str | None) -> str:
    parts = []
    if marketplace:
        parts.append(MARKETPLACES[marketplace])
    if product_id is not None:
        row = conn.execute("SELECT name FROM products WHERE id = ?", (product_id,)).fetchone()
        parts.append(row["name"] if row else f"товар {product_id}")
    if not parts:
        parts.append("все товары и площадки")
    return ", ".join(parts)


def _where(alias: str, product_id: int | None, marketplace: str | None) -> tuple[str, dict[str, Any]]:
    cond, params = "", {}
    if product_id is not None:
        cond += f" AND {alias}.product_id = :p"
        params["p"] = product_id
    if marketplace is not None:
        cond += f" AND {alias}.marketplace = :m"
        params["m"] = marketplace
    return cond, params


def _label(base: str, name: str, mp: str, show_product: bool, show_mp: bool) -> str:
    extra = [x for x, show in ((name, show_product), (MARKETPLACES.get(mp, mp), show_mp)) if show]
    return base + (", " + ", ".join(extra) if extra else "")


def _doc(doc_no: str | None, source: str) -> str:
    return doc_no or ("вручную" if source == "manual" else "")


def _revenue_lines(conn, date_from, date_to, product_id, marketplace, show_product, show_mp) -> list[dict[str, Any]]:
    cond, params = _where("s", product_id, marketplace)
    params.update({"f": date_from, "t": date_to})
    lines = []
    for r in conn.execute(
        f"SELECT s.*, p.name FROM sales s JOIN products p ON p.id = s.product_id "
        f"WHERE s.date BETWEEN :f AND :t{cond} ORDER BY s.date, s.id", params,
    ):
        lines.append({"date": r["date"], "label": _label("Продажа", r["name"], r["marketplace"], show_product, show_mp),
                      "doc": _doc(r["doc_no"], r["source"]), "qty": r["qty"], "price": r["unit_price"],
                      "amount": r["qty"] * r["unit_price"], "note": None, "kind": "sale", "ref": {"type": "sale", "id": r["id"]}})
    for r in conn.execute(
        f"SELECT r.*, s.unit_price, s.marketplace, s.date AS sale_date, s.doc_no AS sale_doc, p.name "
        f"FROM returns r JOIN sales s ON s.id = r.sale_id JOIN products p ON p.id = s.product_id "
        f"WHERE r.date BETWEEN :f AND :t{cond} ORDER BY r.date, r.id", params,
    ):
        lines.append({"date": r["date"], "label": _label("Возврат покупателя", r["name"], r["marketplace"], show_product, show_mp),
                      "doc": _doc(r["doc_no"], r["source"]), "qty": r["qty"], "price": r["unit_price"],
                      "amount": -r["qty"] * r["unit_price"], "note": f"по продаже {_ru_date(r['sale_date'])}",
                      "kind": "return", "ref": {"type": "return", "id": r["id"]}})
    return sorted(lines, key=lambda x: x["date"])


def _cogs_lines(conn, date_from, date_to, product_id, marketplace, show_product, show_mp, sign) -> tuple[list[dict[str, Any]], list[str]]:
    cond, params = _where("s", product_id, marketplace)
    params.update({"f": date_from, "t": date_to})
    lines: list[dict[str, Any]] = []
    per_sale: dict[int, list[str]] = defaultdict(list)
    sale_head: dict[int, str] = {}
    for r in conn.execute(
        f"""
        SELECT a.*, rc.date AS lot_date, rc.doc_no AS lot_doc, rc.source AS lot_source,
               s.id AS sid, s.date AS sale_date, s.qty AS sale_qty, s.marketplace, p.name
        FROM fifo_allocations a
        LEFT JOIN returns r ON r.id = a.return_id
        JOIN sales s ON s.id = COALESCE(a.sale_id, r.sale_id)
        JOIN products p ON p.id = s.product_id
        LEFT JOIN receipts rc ON rc.id = a.receipt_id
        WHERE a.date BETWEEN :f AND :t{cond}
        ORDER BY a.date, a.id
        """,
        params,
    ):
        is_sale = r["sale_id"] is not None
        if r["receipt_id"] is None:
            label = "Без партии: продано больше, чем поступило" if is_sale else "Возврат товара, у которого не было партии"
            amount = None
        else:
            label = f"Партия от {_ru_date(r['lot_date'])}" if is_sale else f"Возврат на склад в партию от {_ru_date(r['lot_date'])}"
            amount = (1 if is_sale else -1) * sign * r["qty"] * r["unit_cost"]
        note = f"продажа {_ru_date(r['sale_date'])}" if is_sale else f"возврат {_ru_date(r['date'])}"
        lines.append({"date": r["date"], "label": _label(label, r["name"], r["marketplace"], show_product, show_mp),
                      "doc": _doc(r["lot_doc"], r["lot_source"] or "") if r["receipt_id"] else "",
                      "qty": r["qty"], "price": r["unit_cost"], "amount": amount, "note": note, "kind": "lot",
                      "ref": {"type": "receipt", "id": r["receipt_id"]} if r["receipt_id"] else None})
        if is_sale:
            sale_head[r["sid"]] = (f"Продажа {_ru_date(r['sale_date'])}, {MARKETPLACES[r['marketplace']]}, "
                                   f"«{r['name']}», {r['sale_qty']} шт")
            if r["receipt_id"] is None:
                per_sale[r["sid"]].append(f"{r['qty']} шт без партии")
            else:
                per_sale[r["sid"]].append(f"{r['qty']} шт из партии {_ru_date(r['lot_date'])} по {rub(r['unit_cost'])} ₽")
    notes = [f"{sale_head[sid]}: {', '.join(parts)}" for sid, parts in per_sale.items()]
    return lines, notes


def _expense_lines(conn, date_from, date_to, product_id, marketplace, kind, show_product, show_mp, sign) -> list[dict[str, Any]]:
    cond, params = _where("f", product_id, marketplace)
    params.update({"f_": date_from, "t_": date_to})
    if kind:
        cond += " AND f.kind = :k"
        params["k"] = kind
    lines = []
    for r in conn.execute(
        f"SELECT f.*, s.date AS sale_date, p.name FROM fin_operations f "
        f"LEFT JOIN sales s ON s.id = f.sale_id JOIN products p ON p.id = f.product_id "
        f"WHERE f.date BETWEEN :f_ AND :t_{cond} "
        f"ORDER BY f.date, CASE f.kind WHEN 'commission' THEN 1 WHEN 'logistics' THEN 2 WHEN 'ads' THEN 3 ELSE 4 END, f.id",
        params,
    ):
        lines.append({"date": r["date"], "label": _label(KIND_LABELS[r["kind"]], r["name"], r["marketplace"], show_product, show_mp),
                      "doc": _doc(r["doc_no"], r["source"]), "qty": None, "price": None,
                      "amount": sign * r["amount"], "kind": "expense",
                      "note": f"по продаже {_ru_date(r['sale_date'])}" if r["sale_date"] else None, "ref": None})
    return lines


def _drill_stock(conn: sqlite3.Connection, as_of: str, product_id: int | None, scope: str) -> dict[str, Any]:
    stock = stock_summary(conn, as_of, product_id)
    lines = []
    for p in stock["products"]:
        for lot in p["lots"]:
            lines.append({"date": lot["date"],
                          "label": f"Партия от {_ru_date(lot['date'])}" + ("" if product_id else f", {p['product']}"),
                          "doc": lot["doc_no"] or "вручную", "qty": lot["remaining"], "price": lot["unit_cost"],
                          "amount": lot["value"], "note": f"осталось {lot['remaining']} из {lot['received']} шт", "kind": "lot",
                          "ref": {"type": "receipt", "id": lot["receipt_id"]}})
    rec = reconciliation(conn, as_of, product_id)
    notes = [
        f"Сверка на {_ru_date(as_of) if as_of != ALL_TO else 'сегодня'}: закуплено {rub(rec['purchased'])} ₽ = "
        f"себестоимость проданного {rub(rec['cogs'])} ₽ + остатки {rub(rec['stock'])} ₽"
        + ("" if rec["ok"] else " — НЕ СХОДИТСЯ"),
        "Остатки считаются по цене партий, из которых товар ещё не продан (FIFO)",
    ]
    return {
        "metric": "stock",
        "title": f"{METRIC_LABELS['stock']}: {scope}",
        "value": stock["value"],
        "subtitle": f"{stock['qty']} шт",
        "groups": [_group("Партии на складе", lines)] if lines else [],
        "formula": None,
        "notes": notes,
        "check": sum(line["amount"] for line in lines) == stock["value"],
    }


# ---- operations list and metadata -------------------------------------------------------------

def operations(conn: sqlite3.Connection, date_from: str, date_to: str) -> dict[str, list[dict[str, Any]]]:
    p = {"f": date_from, "t": date_to}
    receipts = [dict(r) for r in conn.execute(
        "SELECT r.id, r.date, r.product_id, pr.name AS product, r.qty, r.unit_cost, r.qty * r.unit_cost AS total, "
        "r.doc_no, r.source FROM receipts r JOIN products pr ON pr.id = r.product_id "
        "WHERE r.date BETWEEN :f AND :t ORDER BY r.date DESC, r.id DESC", p)]
    sales = [dict(r) for r in conn.execute(
        """
        SELECT s.id, s.date, s.marketplace, s.product_id, pr.name AS product, s.qty, s.unit_price,
               s.qty * s.unit_price AS revenue, s.doc_no, s.source,
               (SELECT SUM(a.qty * a.unit_cost) FROM fifo_allocations a WHERE a.sale_id = s.id) AS cogs,
               (SELECT COALESCE(SUM(a.qty), 0) FROM fifo_allocations a WHERE a.sale_id = s.id AND a.receipt_id IS NULL) AS qty_without_cost,
               (SELECT COALESCE(SUM(f.amount), 0) FROM fin_operations f WHERE f.sale_id = s.id) AS expenses,
               (SELECT COALESCE(SUM(r.qty), 0) FROM returns r WHERE r.sale_id = s.id) AS returned
        FROM sales s JOIN products pr ON pr.id = s.product_id
        WHERE s.date BETWEEN :f AND :t ORDER BY s.date DESC, s.id DESC
        """, p)]
    returns = [dict(r) for r in conn.execute(
        """
        SELECT r.id, r.date, r.qty, r.doc_no, r.source, r.sale_id, s.date AS sale_date, s.marketplace,
               s.product_id, pr.name AS product, r.qty * s.unit_price AS refund,
               (SELECT SUM(a.qty * a.unit_cost) FROM fifo_allocations a WHERE a.return_id = r.id) AS cost_back
        FROM returns r JOIN sales s ON s.id = r.sale_id JOIN products pr ON pr.id = s.product_id
        WHERE r.date BETWEEN :f AND :t ORDER BY r.date DESC, r.id DESC
        """, p)]
    expenses = [dict(r) for r in conn.execute(
        "SELECT f.id, f.date, f.marketplace, f.product_id, pr.name AS product, f.kind, f.amount, f.doc_no, f.source, "
        "s.date AS sale_date FROM fin_operations f JOIN products pr ON pr.id = f.product_id "
        "LEFT JOIN sales s ON s.id = f.sale_id WHERE f.date BETWEEN :f AND :t ORDER BY f.date DESC, f.id DESC", p)]
    for e in expenses:
        e["kind_label"] = KIND_LABELS[e["kind"]]
    return {"receipts": receipts, "sales": sales, "returns": returns, "expenses": expenses}


def meta(conn: sqlite3.Connection) -> dict[str, Any]:
    months = [r[0] for r in conn.execute(
        """
        SELECT DISTINCT substr(date, 1, 7) AS month FROM (
            SELECT date FROM receipts UNION ALL SELECT date FROM sales
            UNION ALL SELECT date FROM returns UNION ALL SELECT date FROM fin_operations
        ) ORDER BY month DESC
        """)]
    bounds = conn.execute(
        "SELECT MIN(date), MAX(date) FROM (SELECT date FROM receipts UNION ALL SELECT date FROM sales "
        "UNION ALL SELECT date FROM returns UNION ALL SELECT date FROM fin_operations)").fetchone()
    products = [dict(r) for r in conn.execute("SELECT id, sku, name FROM products ORDER BY name")]
    return {
        "months": months,
        "first_date": bounds[0],
        "last_date": bounds[1],
        "products": products,
        "marketplaces": [{"code": k, "name": v} for k, v in MARKETPLACES.items()],
        "last_import": last_import(conn),
    }
