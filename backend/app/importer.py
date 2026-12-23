"""Import of marketplace data (JSON files that imitate Ozon and WB API responses).

Every record is first saved as received in raw_payloads with a hash. By the hash a record is new,
changed or the same as before: the same record is skipped, so loading the same data again adds
nothing. A new or changed record is written into the operation tables with an upsert by
(source, external id), and FIFO is recalculated for the products it touches — the product the
record belongs to now and the one it belonged to before — this is how changes made by a
marketplace in a past period get into the numbers.

A record whose product is not in the catalogue, a return whose sale has not arrived yet or that
does not fit its sale, is not saved as seen: it is counted as unmapped, shown as a warning and
taken again on the next import.

The demo has two states of the simulated marketplaces: «base» (the data of the task) and
«updated» (the same data after Ozon sent corrections for a past period). A state is the folder
of that state laid over the base folder, like a later answer of the same API.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .db import BACKEND_DIR, transaction
from .ledger import recompute
from .money import rub, to_kop

FIXTURES = BACKEND_DIR / "fixtures"
DATASETS: dict[str, list[Path]] = {
    "base": [FIXTURES / "base"],
    "updated": [FIXTURES / "updated", FIXTURES / "base"],
}


@dataclass
class ImportResult:
    dataset: str
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    unmapped: int = 0
    warnings: list[str] = field(default_factory=list)
    touched_products: set[int] = field(default_factory=set)

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "added": self.added,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "unmapped": self.unmapped,
            "warnings": self.warnings,
        }


def current_dataset(conn: sqlite3.Connection) -> str:
    """The state the simulated marketplaces are in: once Ozon has sent its corrections, they stay."""
    row = conn.execute("SELECT 1 FROM import_runs WHERE dataset = 'updated' LIMIT 1").fetchone()
    return "updated" if row else "base"


def import_dataset(
    conn: sqlite3.Connection, dataset: str, roots: list[Path] | None = None, own_transaction: bool = True
) -> ImportResult:
    """Load one state of the marketplaces. roots overrides the folders (used by tests)."""
    folders = roots or DATASETS.get(dataset)
    if folders is None:
        raise ValueError(f"unknown dataset {dataset!r}")
    if own_transaction:
        with transaction(conn):
            return _run(conn, dataset, folders)
    return _run(conn, dataset, folders)


def _run(conn: sqlite3.Connection, dataset: str, folders: list[Path]) -> ImportResult:
    importer = _Importer(conn, ImportResult(dataset), folders)
    importer.run()
    res = importer.result
    recompute(conn, res.touched_products)
    _relink_fin_operations(conn)
    conn.execute(
        "INSERT INTO import_runs(started_at, dataset, added, updated, unchanged, unmapped, details) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_now(), dataset, res.added, res.updated, res.unchanged, res.unmapped,
         json.dumps({"warnings": res.warnings}, ensure_ascii=False)),
    )
    return res


def _relink_fin_operations(conn: sqlite3.Connection) -> None:
    """A marketplace charge may arrive before its sale: link it once the sale is there."""
    conn.execute(
        """
        UPDATE fin_operations
        SET sale_id = (SELECT s.id FROM sales s
                       WHERE s.source = fin_operations.source AND s.external_id = fin_operations.sale_ref)
        WHERE sale_ref IS NOT NULL AND sale_id IS NULL
        """
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _split(amount: int, weights: list[int]) -> list[int]:
    """Split kopecks by weights so that the parts add up exactly (largest remainder)."""
    total = sum(weights)
    if total <= 0:
        weights, total = [1] * len(weights), len(weights)
    parts = [amount * w // total for w in weights]
    rest = amount - sum(parts)
    order = sorted(range(len(weights)), key=lambda i: -((amount * weights[i]) % total))
    for i in order[: abs(rest)]:
        parts[i] += 1 if rest > 0 else -1
    return parts


class _Importer:
    def __init__(self, conn: sqlite3.Connection, result: ImportResult, folders: list[Path]) -> None:
        self.conn = conn
        self.result = result
        self.folders = folders
        self.remapped: set[str] = set()  # marketplaces whose product ids moved to another product
        self.changed_postings: set[str] = set()  # their charges are split again even if unchanged

    def _read(self, relative: str) -> Any:
        for folder in self.folders:
            path = folder / relative
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
        return None

    # ---- bookkeeping ------------------------------------------------------------------------

    def _seen(self, source: str, kind: str, external_id: str, payload: Any) -> str:
        """Save the record as received; return 'added', 'updated' or 'unchanged'."""
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(body.encode()).hexdigest()
        row = self.conn.execute(
            "SELECT payload_hash FROM raw_payloads WHERE source = ? AND kind = ? AND external_id = ?",
            (source, kind, external_id),
        ).fetchone()
        now = _now()
        if row is None:
            self.conn.execute(
                "INSERT INTO raw_payloads(source, kind, external_id, payload, payload_hash, first_seen_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (source, kind, external_id, body, digest, now, now),
            )
            self.result.added += 1
            return "added"
        if row["payload_hash"] != digest or source in self.remapped:
            # changed record, or the catalogue moved this marketplace's product ids: parse it again
            self.conn.execute(
                "UPDATE raw_payloads SET payload = ?, payload_hash = ?, last_seen_at = ? "
                "WHERE source = ? AND kind = ? AND external_id = ?",
                (body, digest, now, source, kind, external_id),
            )
            self.result.updated += 1
            return "updated"
        self.conn.execute(
            "UPDATE raw_payloads SET last_seen_at = ? WHERE source = ? AND kind = ? AND external_id = ?",
            (now, source, kind, external_id),
        )
        self.result.unchanged += 1
        return "unchanged"

    def _unmapped(self, message: str) -> None:
        self.result.unmapped += 1
        self.result.warnings.append(message)

    def _listing(self, marketplace: str, external_id: Any) -> int | None:
        row = self.conn.execute(
            "SELECT product_id FROM product_listings WHERE marketplace = ? AND external_id = ?",
            (marketplace, str(external_id)),
        ).fetchone()
        return row["product_id"] if row else None

    def _sale(self, source: str, external_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM sales WHERE source = ? AND external_id = ?", (source, external_id)
        ).fetchone()

    def _touch(self, product_id: int) -> None:
        self.result.touched_products.add(product_id)

    def _touch_previous(self, table: str, source: str, external_id: str) -> None:
        """Before an upsert: the product the record belonged to so far is recalculated too."""
        if table == "returns":
            row = self.conn.execute(
                "SELECT s.product_id FROM returns r JOIN sales s ON s.id = r.sale_id "
                "WHERE r.source = ? AND r.external_id = ?", (source, external_id)).fetchone()
        else:
            row = self.conn.execute(
                f"SELECT product_id FROM {table} WHERE source = ? AND external_id = ?", (source, external_id)
            ).fetchone()
        if row:
            self._touch(row[0])

    def _return_fits(self, sale: sqlite3.Row, date: str, qty: int, source: str, external_id: str, what: str) -> bool:
        returned = self.conn.execute(
            "SELECT COALESCE(SUM(qty), 0) FROM returns WHERE sale_id = ? AND NOT (source = ? AND external_id = ?)",
            (sale["id"], source, external_id),
        ).fetchone()[0]
        if date < sale["date"]:
            self._unmapped(f"{what}: дата возврата раньше продажи {sale['doc_no']}")
            return False
        if qty > sale["qty"] - returned:
            self._unmapped(f"{what}: по продаже {sale['doc_no']} уже нечего возвращать")
            return False
        return True

    def _upsert_return(self, sale: sqlite3.Row, date: str, qty: int, doc_no: str, source: str, external_id: str) -> None:
        self._touch_previous("returns", source, external_id)
        self.conn.execute(
            "INSERT INTO returns(sale_id, date, qty, doc_no, source, external_id) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(source, external_id) DO UPDATE SET sale_id = excluded.sale_id, date = excluded.date, "
            "qty = excluded.qty, doc_no = excluded.doc_no",
            (sale["id"], date, qty, doc_no, source, external_id),
        )
        self._touch(sale["product_id"])

    def _upsert_sale(self, marketplace: str, product_id: int, date: str, qty: int, unit_price: int,
                     doc_no: str, external_id: str) -> None:
        self._touch_previous("sales", marketplace, external_id)
        self.conn.execute(
            "INSERT INTO sales(marketplace, product_id, date, qty, unit_price, doc_no, source, external_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(source, external_id) DO UPDATE SET product_id = excluded.product_id, date = excluded.date, "
            "qty = excluded.qty, unit_price = excluded.unit_price, doc_no = excluded.doc_no",
            (marketplace, product_id, date, qty, unit_price, doc_no, marketplace, external_id),
        )
        self._touch(product_id)

    def _replace_fin_ops(self, source: str, prefix: str, ops: list[dict[str, Any]]) -> None:
        """All charges of one marketplace document are replaced together, so a charge that the
        marketplace removed in a later version disappears as well."""
        self.conn.execute(
            "DELETE FROM fin_operations WHERE source = ? AND external_id LIKE ?", (source, f"{prefix}:%")
        )
        for op in ops:
            if op["amount"] == 0:
                continue
            sale = self._sale(source, op["sale_ref"]) if op.get("sale_ref") else None
            self.conn.execute(
                "INSERT INTO fin_operations(marketplace, product_id, sale_id, sale_ref, date, kind, amount, doc_no, source, external_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (op["marketplace"], op["product_id"], sale["id"] if sale else None, op.get("sale_ref"),
                 op["date"], op["kind"], op["amount"], op["doc_no"], source, f"{prefix}:{op['part']}"),
            )

    # ---- datasets -----------------------------------------------------------------------------

    def run(self) -> None:
        if catalog := self._read("products.json"):
            self._catalog(catalog)
        if purchases := self._read("purchases.json"):
            self._purchases(purchases)
        if data := self._read("ozon/postings.json"):
            self._ozon_postings(data)
        if data := self._read("ozon/returns.json"):
            self._ozon_returns(data)
        if data := self._read("ozon/finance.json"):
            self._ozon_finance(data)
        if data := self._read("ozon/ads.json"):
            self._ads(data, "ozon", "sku", "spent")
        if data := self._read("wb/sales.json"):
            self._wb_sales(data)
        if data := self._read("wb/report.json"):
            self._wb_report(data)
        if data := self._read("wb/ads.json"):
            self._ads(data, "wb", "nmId", "sum")

    def _catalog(self, data: dict[str, Any]) -> None:
        for item in data["products"]:
            self.conn.execute(
                "INSERT INTO products(sku, name) VALUES (?, ?) ON CONFLICT(sku) DO UPDATE SET name = excluded.name",
                (item["sku"], item["name"]),
            )
            product_id = self.conn.execute("SELECT id FROM products WHERE sku = ?", (item["sku"],)).fetchone()["id"]
            for marketplace, listing in item.get("listings", {}).items():
                if marketplace == "ozon":
                    external_id, article = listing["sku"], listing.get("offer_id")
                else:
                    external_id, article = listing["nmId"], listing.get("supplierArticle")
                before = self._listing(marketplace, external_id)
                if before is not None and before != product_id:
                    self.remapped.add(marketplace)
                    self._touch(before)
                    self.result.warnings.append(
                        f"{'Ozon' if marketplace == 'ozon' else 'WB'}: карточка {external_id} теперь относится к «{item['name']}», "
                        "операции по ней пересчитаны"
                    )
                self.conn.execute(
                    "INSERT INTO product_listings(product_id, marketplace, external_id, external_article) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(marketplace, external_id) DO UPDATE SET product_id = excluded.product_id, "
                    "external_article = excluded.external_article",
                    (product_id, marketplace, str(external_id), article),
                )

    def _purchases(self, data: dict[str, Any]) -> None:
        for row in data["receipts"]:
            product = self.conn.execute("SELECT id FROM products WHERE sku = ?", (row["sku"],)).fetchone()
            if product is None:
                self._unmapped(f"Поступление {row['id']}: товара с артикулом {row['sku']} нет в справочнике")
                continue
            if self._seen("purchases", "receipt", row["id"], row) == "unchanged":
                continue
            self._touch_previous("receipts", "purchases", row["id"])
            self.conn.execute(
                "INSERT INTO receipts(product_id, date, qty, unit_cost, doc_no, source, external_id) "
                "VALUES (?, ?, ?, ?, ?, 'purchases', ?) "
                "ON CONFLICT(source, external_id) DO UPDATE SET product_id = excluded.product_id, date = excluded.date, "
                "qty = excluded.qty, unit_cost = excluded.unit_cost, doc_no = excluded.doc_no",
                (product["id"], row["date"], int(row["qty"]), to_kop(row["price"]), row["id"], row["id"]),
            )
            self._touch(product["id"])

    def _ozon_postings(self, data: dict[str, Any]) -> None:
        for posting in data["result"]:
            number = posting["posting_number"]
            missing = [line["sku"] for line in posting["products"] if self._listing("ozon", line["sku"]) is None]
            if missing:
                self._unmapped(f"Ozon, отправление {number}: товар sku {missing[0]} не найден в справочнике")
                continue
            if self._seen("ozon", "posting", number, posting) == "unchanged":
                continue
            self.changed_postings.add(number)
            seen: dict[Any, int] = {}
            for line in posting["products"]:
                product_id = self._listing("ozon", line["sku"])
                assert product_id is not None
                # the same sku can come in two lines (e.g. at two prices): the second one gets a number
                seen[line["sku"]] = seen.get(line["sku"], 0) + 1
                external_id = f"{number}/{line['sku']}" + (f"/{seen[line['sku']]}" if seen[line["sku"]] > 1 else "")
                if posting.get("status") == "cancelled":
                    self._touch_previous("sales", "ozon", external_id)
                    self.conn.execute("DELETE FROM sales WHERE source = 'ozon' AND external_id = ?", (external_id,))
                else:
                    self._upsert_sale("ozon", product_id, posting["in_process_at"][:10], int(line["quantity"]),
                                      to_kop(line["price"]), number, external_id)

    def _ozon_returns(self, data: dict[str, Any]) -> None:
        for item in data["returns"]:
            external_id = str(item["id"])
            what = f"Ozon, возврат {external_id}"
            sale = self._sale("ozon", f"{item['posting_number']}/{item['sku']}")
            if sale is None:
                self._unmapped(f"{what}: продажа {item['posting_number']} ещё не загружена")
                continue
            date, qty = item["returned_to_seller_date_time"][:10], int(item["quantity"])
            if not self._return_fits(sale, date, qty, "ozon", external_id, what):
                continue
            if self._seen("ozon", "return", external_id, item) == "unchanged":
                continue
            self._upsert_return(sale, date, qty, f"возврат {external_id}", "ozon", external_id)

    def _ozon_finance(self, data: dict[str, Any]) -> None:
        for op in data["result"]["operations"]:
            op_id = str(op["operation_id"])
            # an item repeated in the operation is one product: keep each sku once, in order
            items = list({it["sku"]: it for it in op.get("items") or []}.values())
            products = [self._listing("ozon", it["sku"]) for it in items]
            if not items or None in products:
                self._unmapped(f"Ozon, операция {op_id}: товар не найден в справочнике")
                continue
            status = self._seen("ozon", "finance", op_id, op)
            posting = (op.get("posting") or {}).get("posting_number")
            refs = [f"{posting}/{it['sku']}" if posting else None for it in items]
            self._check_accruals(op, refs)
            if status == "unchanged" and posting not in self.changed_postings:
                continue
            # one operation can cover several products of a posting: split the charges by their revenue
            weights = []
            for ref in refs:
                weights.append(sum(s["qty"] * s["unit_price"] for s in self._posting_lines(ref)))
            services: dict[str, int] = {}  # a service listed twice is summed up
            for service in op.get("services", []):
                services[service["name"]] = services.get(service["name"], 0) - to_kop(service["price"])
            charges = [("commission", "commission", -to_kop(op.get("sale_commission", 0)))]
            charges += [(_ozon_service_kind(name), name, amount) for name, amount in services.items()]
            ops = []
            for kind, part, amount in charges:
                for it, product_id, ref, share in zip(items, products, refs, _split(amount, weights)):
                    ops.append({"marketplace": "ozon", "product_id": product_id, "sale_ref": ref,
                                "date": op["operation_date"][:10], "doc_no": f"операция Ozon {op_id}",
                                "kind": kind, "part": part if len(items) == 1 else f"{part}/{it['sku']}",
                                "amount": share})
            self._replace_fin_ops("ozon", op_id, ops)
            for product_id in products:
                self._touch(product_id)  # type: ignore[arg-type]

    def _posting_lines(self, ref: str | None) -> list[sqlite3.Row]:
        """All sale lines of one product in a posting: number/sku, number/sku/2, …"""
        if not ref:
            return []
        return self.conn.execute(
            "SELECT * FROM sales WHERE source = 'ozon' AND (external_id = ? OR external_id LIKE ?) ORDER BY id",
            (ref, f"{ref}/%"),
        ).fetchall()

    def _check_accruals(self, op: dict[str, Any], refs: list[str | None]) -> None:
        """Completeness check: what Ozon paid for a delivery must match the sales we have."""
        if op.get("operation_type") != "OperationAgentDeliveredToCustomer" or not all(refs):
            return
        lines = [self._posting_lines(ref) for ref in refs]
        sales = [s for group in lines for s in group]
        if not all(lines):
            self.result.warnings.append(f"Ozon, операция {op['operation_id']}: продажи нет в загруженных отправлениях")
            return
        accrued = to_kop(op.get("accruals_for_sale", 0))
        expected = sum(s["qty"] * s["unit_price"] for s in sales)
        if accrued != expected:
            self.result.warnings.append(
                f"Ozon, отправление {sales[0]['doc_no']}: начислено {rub(accrued)} ₽, а по отправлению {rub(expected)} ₽"
            )

    def _wb_sales(self, data: dict[str, Any]) -> None:
        for row in data["rows"]:
            srid = row["srid"]
            product_id = self._listing("wb", row["nmId"])
            if product_id is None:
                self._unmapped(f"WB, продажа {row['saleID']}: товар nmId {row['nmId']} не найден в справочнике")
                continue
            if row["saleID"].startswith("R"):
                self._wb_return(row)
                continue
            if self._seen("wb", "sale", srid, row) == "unchanged":
                continue
            self._upsert_sale("wb", product_id, row["date"][:10], 1, to_kop(row["priceWithDisc"]), row["saleID"], srid)

    def _wb_return(self, row: dict[str, Any]) -> None:
        # Assumption of the prototype: a WB return row (saleID starting with R) carries the srid of the sale
        what = f"WB, возврат {row['saleID']}"
        sale = self._sale("wb", row["srid"])
        if sale is None:
            self._unmapped(f"{what}: продажа {row['srid']} ещё не загружена")
            return
        if not self._return_fits(sale, row["date"][:10], 1, "wb", row["saleID"], what):
            return
        if self._seen("wb", "return", row["saleID"], row) == "unchanged":
            return
        self._upsert_return(sale, row["date"][:10], 1, row["saleID"], "wb", row["saleID"])

    def _wb_report(self, data: dict[str, Any]) -> None:
        for row in data["rows"]:
            rrd_id = str(row["rrd_id"])
            product_id = self._listing("wb", row["nm_id"])
            if product_id is None:
                self._unmapped(f"WB, строка отчёта {rrd_id}: товар nmId {row['nm_id']} не найден в справочнике")
                continue
            if self._seen("wb", "report", rrd_id, row) == "unchanged":
                continue
            # Assumption: in a «Возврат» row the commission comes back to the seller, delivery is still a cost
            sign = -1 if row.get("doc_type_name") == "Возврат" else 1
            common = {"marketplace": "wb", "product_id": product_id, "sale_ref": row.get("srid"),
                      "date": row["rr_dt"][:10], "doc_no": f"отчёт WB, строка {rrd_id}"}
            self._replace_fin_ops("wb", rrd_id, [
                {**common, "kind": "commission", "part": "commission",
                 "amount": sign * to_kop(row.get("ppvz_sales_commission", 0))},
                {**common, "kind": "logistics", "part": "delivery", "amount": to_kop(row.get("delivery_rub", 0))},
            ])
            self._touch(product_id)

    def _ads(self, data: dict[str, Any], marketplace: str, id_field: str, amount_field: str) -> None:
        name = "Ozon" if marketplace == "ozon" else "WB"
        for row in data["rows"]:
            product_id = self._listing(marketplace, row[id_field])
            if product_id is None:
                self._unmapped(f"{name}, реклама {row['id']}: товар {row[id_field]} не найден в справочнике")
                continue
            if self._seen(marketplace, "ads", row["id"], row) == "unchanged":
                continue
            self._replace_fin_ops(marketplace, row["id"], [{
                "marketplace": marketplace, "product_id": product_id, "sale_ref": None, "date": row["date"],
                "kind": "ads", "part": "ads", "amount": to_kop(row[amount_field]), "doc_no": f"реклама {name}",
            }])
            self._touch(product_id)


def _ozon_service_kind(name: str) -> str:
    if "Logistic" in name or "Delivery" in name:
        return "logistics"
    if "Marketing" in name or "Promotion" in name:
        return "ads"
    return "other"
