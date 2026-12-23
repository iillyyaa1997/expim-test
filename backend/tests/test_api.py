"""The screen's API: adding a sale recalculates the numbers; a wrong sale is refused with a clear message."""


def december(client):
    return client.get("/api/summary", params={"from": "2026-12-01", "to": "2026-12-31"}).json()


def product(client, name):
    return next(p["id"] for p in client.get("/api/meta").json()["products"] if p["name"] == name)


def test_added_sale_is_in_the_numbers_at_once(client):
    assert december(client)["totals"]["profit"] == 161000
    body = {"marketplace": "ozon", "product_id": product(client, "Товар Б"), "date": "2026-12-10", "qty": 1,
            "unit_price": "1300", "commission": "130"}
    r = client.post("/api/sales", json=body)
    assert r.status_code == 200, r.text
    changes = {c["key"]: (c["before"], c["after"]) for c in r.json()["changes"]}
    assert changes["profit"] == (161000, 161000 + 130000 - 60000 - 13000)
    assert december(client)["totals"]["profit"] == 218000


def test_sale_beyond_stock_gets_a_readable_refusal(client):
    body = {"marketplace": "wb", "product_id": product(client, "Товар А"), "date": "2026-12-10", "qty": 5,
            "unit_price": "1500"}
    r = client.post("/api/sales", json=body)
    assert r.status_code == 409
    assert "Не хватает товара" in r.json()["detail"]


def test_reset_brings_back_the_task_data(client):
    client.post("/api/import", json={"dataset": "updated"})
    assert december(client)["totals"]["profit"] == 113500
    client.post("/api/reset")
    assert december(client)["totals"]["profit"] == 161000


def test_loading_marketplace_data_after_corrections_keeps_them(client):
    client.post("/api/import", json={"dataset": "updated"})
    r = client.post("/api/import", json={"dataset": "current"}).json()
    assert (r["result"]["added"], r["result"]["updated"], r["changes"]) == (0, 0, [])
    assert december(client)["totals"]["profit"] == 113500


def test_future_dates_are_refused(client):
    body = {"marketplace": "ozon", "product_id": product(client, "Товар Б"), "date": "2099-01-01", "qty": 1,
            "unit_price": "1300"}
    r = client.post("/api/sales", json=body)
    assert (r.status_code, r.json()["detail"]) == (422, "Дата операции не может быть в будущем")
    r = client.get("/api/summary", params={"from": "2026-12-31", "to": "2026-12-01"})
    assert r.status_code == 422
