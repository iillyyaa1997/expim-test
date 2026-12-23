-- Схема базы прототипа управленческого учёта.
-- Деньги хранятся в копейках (INTEGER), даты — строками YYYY-MM-DD.
-- Таблицы операций (receipts, sales, returns, fin_operations) — первичные данные.
-- fifo_allocations — производная таблица: пересчитывается из первичных данных и в любой момент
-- может быть построена заново.

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY,
    sku         TEXT NOT NULL UNIQUE,              -- свой артикул компании
    name        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplaces (
    code        TEXT PRIMARY KEY,                  -- 'ozon', 'wb'
    name        TEXT NOT NULL
);

-- Карточка товара на площадке: у одного товара на Ozon и WB свои идентификаторы
CREATE TABLE IF NOT EXISTS product_listings (
    id               INTEGER PRIMARY KEY,
    product_id       INTEGER NOT NULL REFERENCES products(id),
    marketplace      TEXT NOT NULL REFERENCES marketplaces(code),
    external_id      TEXT NOT NULL,                -- Ozon: sku, WB: nmId
    external_article TEXT,                         -- Ozon: offer_id, WB: supplierArticle
    UNIQUE (marketplace, external_id)
);

-- Поступление = партия товара со своей ценой закупки
CREATE TABLE IF NOT EXISTS receipts (
    id          INTEGER PRIMARY KEY,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    date        TEXT NOT NULL,
    qty         INTEGER NOT NULL CHECK (qty > 0),
    unit_cost   INTEGER NOT NULL CHECK (unit_cost >= 0),
    doc_no      TEXT,
    source      TEXT NOT NULL,                     -- 'manual' | 'purchases'
    external_id TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS sales (
    id          INTEGER PRIMARY KEY,
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    product_id  INTEGER NOT NULL REFERENCES products(id),
    date        TEXT NOT NULL,
    qty         INTEGER NOT NULL CHECK (qty > 0),
    unit_price  INTEGER NOT NULL CHECK (unit_price >= 0),
    doc_no      TEXT,                              -- номер отправления / заказа на площадке
    source      TEXT NOT NULL,                     -- 'manual' | 'ozon' | 'wb'
    external_id TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, external_id)
);

-- Возврат покупателя всегда ссылается на продажу: так известна цена и партии, из которых ушёл товар
CREATE TABLE IF NOT EXISTS returns (
    id          INTEGER PRIMARY KEY,
    sale_id     INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    date        TEXT NOT NULL,
    qty         INTEGER NOT NULL CHECK (qty > 0),
    doc_no      TEXT,
    source      TEXT NOT NULL,
    external_id TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, external_id)
);

-- Финансовые операции площадок: комиссия, логистика, реклама и прочее.
-- amount > 0 — расход, amount < 0 — возврат расхода (например, комиссии при возврате товара).
-- sale_id заполнен, когда площадка привязала начисление к конкретной продаже.
CREATE TABLE IF NOT EXISTS fin_operations (
    id          INTEGER PRIMARY KEY,
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    product_id  INTEGER NOT NULL REFERENCES products(id),
    sale_id     INTEGER REFERENCES sales(id) ON DELETE SET NULL,
    sale_ref    TEXT,                              -- ссылка площадки на продажу (отправление / srid)
    date        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('commission', 'logistics', 'ads', 'other')),
    amount      INTEGER NOT NULL,
    doc_no      TEXT,
    source      TEXT NOT NULL,
    external_id TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, external_id)
);

-- Списание по FIFO: какая продажа забрала сколько штук из какой партии и по какой цене.
-- Для возврата — сколько штук и в какую партию вернулось.
-- receipt_id IS NULL — партии не нашлось (продано больше, чем поступило): себестоимость неизвестна.
CREATE TABLE IF NOT EXISTS fifo_allocations (
    id          INTEGER PRIMARY KEY,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    sale_id     INTEGER REFERENCES sales(id) ON DELETE CASCADE,
    return_id   INTEGER REFERENCES returns(id) ON DELETE CASCADE,
    receipt_id  INTEGER REFERENCES receipts(id) ON DELETE CASCADE,
    date        TEXT NOT NULL,                     -- дата продажи или возврата
    qty         INTEGER NOT NULL CHECK (qty > 0),
    unit_cost   INTEGER,
    CHECK ((sale_id IS NULL) <> (return_id IS NULL))
);

-- Данные площадок в том виде, как пришли: по хэшу видно, новая запись, изменённая или та же самая
CREATE TABLE IF NOT EXISTS raw_payloads (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,
    kind          TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    payload       TEXT NOT NULL,
    payload_hash  TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    UNIQUE (source, kind, external_id)
);

CREATE TABLE IF NOT EXISTS import_runs (
    id          INTEGER PRIMARY KEY,
    started_at  TEXT NOT NULL,
    dataset     TEXT NOT NULL,
    added       INTEGER NOT NULL,
    updated     INTEGER NOT NULL,
    unchanged   INTEGER NOT NULL,
    unmapped    INTEGER NOT NULL,
    details     TEXT NOT NULL                      -- JSON: предупреждения импорта
);

CREATE INDEX IF NOT EXISTS ix_sales_date ON sales(date);
CREATE INDEX IF NOT EXISTS ix_sales_product ON sales(product_id, marketplace);
CREATE INDEX IF NOT EXISTS ix_returns_sale ON returns(sale_id);
CREATE INDEX IF NOT EXISTS ix_fin_date ON fin_operations(date);
CREATE INDEX IF NOT EXISTS ix_fin_product ON fin_operations(product_id, marketplace);
CREATE INDEX IF NOT EXISTS ix_alloc_product ON fifo_allocations(product_id);
CREATE INDEX IF NOT EXISTS ix_alloc_receipt ON fifo_allocations(receipt_id, date);
CREATE INDEX IF NOT EXISTS ix_alloc_sale ON fifo_allocations(sale_id);
CREATE INDEX IF NOT EXISTS ix_alloc_return ON fifo_allocations(return_id);
