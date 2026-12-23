import pytest
from fastapi.testclient import TestClient

from app.db import connect, init_schema
from app.importer import import_dataset

DEC = ("2026-12-01", "2026-12-31")


@pytest.fixture
def conn(tmp_path):
    """A fresh database with the test data from the task."""
    c = connect(str(tmp_path / "test.db"))
    init_schema(c)
    import_dataset(c, "base")
    yield c
    c.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPIM_DB", str(tmp_path / "api.db"))
    from app.main import app

    with TestClient(app) as c:
        yield c


def product_id(conn, sku):
    return conn.execute("SELECT id FROM products WHERE sku = ?", (sku,)).fetchone()["id"]


def sale_id(conn, marketplace, sku):
    return conn.execute(
        "SELECT s.id FROM sales s JOIN products p ON p.id = s.product_id WHERE s.marketplace = ? AND p.sku = ?",
        (marketplace, sku),
    ).fetchone()["id"]


def pair(summary, marketplace, product):
    for p in summary["products"]:
        for row in p["rows"]:
            if row["marketplace"] == marketplace and row["product"] == product:
                return row
    raise AssertionError(f"no row {marketplace} {product}")


def assert_books_consistent(conn):
    """Self-checks of the books: every sale and return fully allocated, lots never over-used, same product."""
    from app.ledger import check_invariants

    assert check_invariants(conn) == []
