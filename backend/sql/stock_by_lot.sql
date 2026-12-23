-- Отчёт: остатки товара по партиям и их стоимость по цене закупки на дату.
--
-- Параметр: :as_of — дата YYYY-MM-DD (конец выбранного периода).
-- Остаток партии = поступило − забрали продажи по FIFO + вернули возвраты, всё на дату :as_of.
-- Деньги — в копейках.

SELECT r.id                                       AS receipt_id,
       r.product_id,
       p.name                                     AS product,
       r.date,
       r.doc_no,
       r.qty                                      AS received,
       r.unit_cost,
       r.qty
         - COALESCE(SUM(CASE WHEN a.sale_id IS NOT NULL THEN a.qty END), 0)
         + COALESCE(SUM(CASE WHEN a.return_id IS NOT NULL THEN a.qty END), 0) AS remaining
FROM receipts r
JOIN products p ON p.id = r.product_id
LEFT JOIN fifo_allocations a ON a.receipt_id = r.id AND a.date <= :as_of
WHERE r.date <= :as_of
GROUP BY r.id
ORDER BY p.name, r.date, r.id;
