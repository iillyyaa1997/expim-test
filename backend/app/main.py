"""HTTP API of the prototype and the built screen (static files)."""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Iterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field

from . import operations, reports
from .db import connect, init_schema
from .importer import current_dataset, import_dataset
from .ledger import BusinessRuleError
from .money import to_kop

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI) -> Any:
    conn = connect()
    try:
        init_schema(conn)
        if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            import_dataset(conn, "base")
    finally:
        conn.close()
    yield


app = FastAPI(title="EXPIM — управленческий учёт (прототип)", lifespan=lifespan)


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
DateFrom = Annotated[dt.date | None, Query(alias="from")]
DateTo = Annotated[dt.date | None, Query(alias="to")]

FIELD_NAMES = {
    "from": "начало периода", "to": "конец периода",
    "product_id": "товар", "marketplace": "площадка", "date": "дата", "qty": "количество",
    "unit_cost": "цена закупки", "unit_price": "цена продажи", "commission": "комиссия",
    "logistics": "логистика", "ads": "реклама", "doc_no": "номер документа", "sale_id": "продажа",
}
FUTURE_DATE = "Дата операции не может быть в будущем"


@app.exception_handler(BusinessRuleError)
async def business_rule_error(_: Request, exc: BusinessRuleError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = []
    if any("date in the future" in str(err.get("msg", "")) for err in exc.errors()):
        return JSONResponse(status_code=422, content={"detail": FUTURE_DATE})
    for err in exc.errors():
        name = str(err["loc"][-1]) if err.get("loc") else ""
        fields.append(FIELD_NAMES.get(name, name))
    unique = ", ".join(dict.fromkeys(f for f in fields if f))
    return JSONResponse(status_code=422, content={"detail": f"Проверьте поля: {unique}" if unique else "Проверьте поля формы"})


def _period(date_from: dt.date | None, date_to: dt.date | None) -> tuple[str, str]:
    f = date_from.isoformat() if date_from else reports.ALL_FROM
    t = date_to.isoformat() if date_to else reports.ALL_TO
    if f > t:
        raise HTTPException(status_code=422, detail="Начало периода позже конца")
    return f, t


def _not_future(value: dt.date) -> dt.date:
    # +1 day: the server counts days in UTC, the owner in his own time zone
    if value > dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1):
        raise ValueError("date in the future")
    if value < dt.date(2000, 1, 1):
        raise ValueError("date too early")
    return value


OpDate = Annotated[dt.date, AfterValidator(_not_future)]


def _with_changes(conn: sqlite3.Connection, action: Any) -> dict[str, Any]:
    """Run a write and report how the all-time numbers changed, for the «пересчитано» message."""
    before = reports.all_time_totals(conn)
    result = action()
    after = reports.all_time_totals(conn)
    keys = ("revenue", "cogs", "expenses", "profit", "stock")
    return {
        "result": result,
        "changes": [{"key": k, "before": before[k], "after": after[k]} for k in keys if before[k] != after[k]],
    }


# ---- read --------------------------------------------------------------------------------------

@app.get("/api/meta")
def get_meta(conn: Conn) -> dict[str, Any]:
    return reports.meta(conn)


@app.get("/api/summary")
def get_summary(conn: Conn, date_from: DateFrom = None, date_to: DateTo = None) -> dict[str, Any]:
    return reports.summary(conn, *_period(date_from, date_to))


@app.get("/api/drill")
def get_drill(
    conn: Conn,
    metric: Literal["profit", "revenue", "cogs", "expenses", "stock"],
    date_from: DateFrom = None,
    date_to: DateTo = None,
    product_id: int | None = None,
    marketplace: Literal["ozon", "wb"] | None = None,
    kind: Literal["commission", "logistics", "ads", "other"] | None = None,
) -> dict[str, Any]:
    return reports.drill(conn, metric, *_period(date_from, date_to), product_id, marketplace, kind)


@app.get("/api/operations")
def get_operations(conn: Conn, date_from: DateFrom = None, date_to: DateTo = None) -> dict[str, Any]:
    return reports.operations(conn, *_period(date_from, date_to))


# ---- write -------------------------------------------------------------------------------------

Money = Annotated[Decimal, Field(ge=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)]


class ReceiptIn(BaseModel):
    product_id: int
    date: OpDate
    qty: int = Field(gt=0, le=1_000_000)
    unit_cost: Money
    doc_no: str | None = Field(default=None, max_length=64)


class SaleIn(BaseModel):
    marketplace: Literal["ozon", "wb"]
    product_id: int
    date: OpDate
    qty: int = Field(gt=0, le=1_000_000)
    unit_price: Money
    commission: Money | None = None
    logistics: Money | None = None
    ads: Money | None = None
    doc_no: str | None = Field(default=None, max_length=64)


class ReturnIn(BaseModel):
    sale_id: int
    date: OpDate
    qty: int = Field(gt=0, le=1_000_000)


class ImportIn(BaseModel):
    # current — забрать данные площадок в том состоянии, в каком они сейчас;
    # updated — Ozon прислал исправления задним числом, забрать их
    dataset: Literal["current", "updated"]


@app.post("/api/receipts")
def post_receipt(body: ReceiptIn, conn: Conn) -> dict[str, Any]:
    return _with_changes(conn, lambda: {"id": operations.add_receipt(
        conn, product_id=body.product_id, date=body.date.isoformat(), qty=body.qty,
        unit_cost=to_kop(body.unit_cost), doc_no=body.doc_no)})


@app.post("/api/sales")
def post_sale(body: SaleIn, conn: Conn) -> dict[str, Any]:
    expenses = {k: to_kop(v) for k in ("commission", "logistics", "ads") if (v := getattr(body, k)) is not None}
    return _with_changes(conn, lambda: {"id": operations.add_sale(
        conn, marketplace=body.marketplace, product_id=body.product_id, date=body.date.isoformat(), qty=body.qty,
        unit_price=to_kop(body.unit_price), expenses=expenses, doc_no=body.doc_no)})


@app.post("/api/returns")
def post_return(body: ReturnIn, conn: Conn) -> dict[str, Any]:
    return _with_changes(conn, lambda: {"id": operations.add_return(
        conn, sale_id=body.sale_id, date=body.date.isoformat(), qty=body.qty)})


@app.delete("/api/operations/{kind}/{op_id}")
def delete_operation(kind: Literal["receipt", "sale", "return"], op_id: int, conn: Conn) -> dict[str, Any]:
    return _with_changes(conn, lambda: operations.delete_manual(conn, kind, op_id))


@app.post("/api/import")
def post_import(body: ImportIn, conn: Conn) -> dict[str, Any]:
    dataset = current_dataset(conn) if body.dataset == "current" else "updated"
    return _with_changes(conn, lambda: import_dataset(conn, dataset).as_dict())


@app.post("/api/reset")
def post_reset(conn: Conn) -> dict[str, Any]:
    return _with_changes(conn, lambda: operations.reset(conn))


@app.get("/api/health")
def health(conn: Conn) -> dict[str, str]:
    conn.execute("SELECT 1").fetchone()
    return {"status": "ok"}


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
