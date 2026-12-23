-- Отчёт: выручка, себестоимость по FIFO, расходы площадок, прибыль и маржа
-- по каждой паре «товар × площадка» за период.
--
-- Параметры: :date_from, :date_to — даты YYYY-MM-DD включительно.
-- Деньги — в копейках. Маржа = прибыль / выручка, в процентах с одним знаком после запятой,
-- округление половины от нуля; считается целочисленно, без float, поэтому совпадает с расчётом в коде.
-- При нулевой или отрицательной выручке (в периоде одни возвраты) маржи нет.
--
-- Правила периода:
--   выручка и себестоимость продажи — в периоде даты продажи;
--   возврат уменьшает выручку и себестоимость в периоде даты возврата;
--   расходы площадок — в периоде даты начисления.
-- Этот же запрос выполняет API (/api/summary), так что отчёт на экране и SQL не расходятся.

WITH
sold AS (
    SELECT s.product_id, s.marketplace,
           SUM(s.qty)                AS qty,
           SUM(s.qty * s.unit_price) AS revenue
    FROM sales s
    WHERE s.date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace
),
returned AS (
    SELECT s.product_id, s.marketplace,
           SUM(r.qty)                AS qty,
           SUM(r.qty * s.unit_price) AS refund
    FROM returns r
    JOIN sales s ON s.id = r.sale_id
    WHERE r.date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace
),
cost AS (
    -- списание по FIFO: продажа (+), возврат на склад (−)
    SELECT s.product_id, s.marketplace,
           SUM(CASE WHEN a.sale_id IS NOT NULL THEN a.qty * a.unit_cost
                    ELSE -a.qty * a.unit_cost END)                         AS cogs,
           SUM(CASE WHEN a.receipt_id IS NOT NULL THEN 0
                    WHEN a.sale_id IS NOT NULL THEN a.qty ELSE -a.qty END) AS qty_without_cost
    FROM fifo_allocations a
    LEFT JOIN returns r ON r.id = a.return_id
    JOIN sales s ON s.id = COALESCE(a.sale_id, r.sale_id)
    WHERE a.date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace
),
spent AS (
    SELECT f.product_id, f.marketplace,
           SUM(CASE WHEN f.kind = 'commission' THEN f.amount ELSE 0 END) AS commission,
           SUM(CASE WHEN f.kind = 'logistics'  THEN f.amount ELSE 0 END) AS logistics,
           SUM(CASE WHEN f.kind = 'ads'        THEN f.amount ELSE 0 END) AS ads,
           SUM(CASE WHEN f.kind = 'other'      THEN f.amount ELSE 0 END) AS other,
           SUM(f.amount)                                                AS expenses
    FROM fin_operations f
    WHERE f.date BETWEEN :date_from AND :date_to
    GROUP BY f.product_id, f.marketplace
),
pairs AS (
    SELECT product_id, marketplace FROM sold
    UNION SELECT product_id, marketplace FROM returned
    UNION SELECT product_id, marketplace FROM cost
    UNION SELECT product_id, marketplace FROM spent
),
report AS (
    SELECT p.id                                                     AS product_id,
           p.name                                                   AS product,
           m.code                                                   AS marketplace,
           m.name                                                   AS marketplace_name,
           COALESCE(sold.qty, 0) - COALESCE(returned.qty, 0)        AS qty,
           COALESCE(sold.revenue, 0) - COALESCE(returned.refund, 0) AS revenue,
           COALESCE(cost.cogs, 0)                                   AS cogs,
           COALESCE(spent.commission, 0)                            AS commission,
           COALESCE(spent.logistics, 0)                             AS logistics,
           COALESCE(spent.ads, 0)                                   AS ads,
           COALESCE(spent.other, 0)                                 AS other,
           COALESCE(spent.expenses, 0)                              AS expenses,
           COALESCE(cost.qty_without_cost, 0)                       AS qty_without_cost
    FROM pairs
    JOIN products p     ON p.id = pairs.product_id
    JOIN marketplaces m ON m.code = pairs.marketplace
    LEFT JOIN sold     ON sold.product_id = pairs.product_id     AND sold.marketplace = pairs.marketplace
    LEFT JOIN returned ON returned.product_id = pairs.product_id AND returned.marketplace = pairs.marketplace
    LEFT JOIN cost     ON cost.product_id = pairs.product_id     AND cost.marketplace = pairs.marketplace
    LEFT JOIN spent    ON spent.product_id = pairs.product_id    AND spent.marketplace = pairs.marketplace
)
SELECT report.*,
       revenue - cogs - expenses AS profit,
       CASE WHEN revenue > 0
            THEN ((revenue - cogs - expenses) * 2000
                  + CASE WHEN revenue - cogs - expenses >= 0 THEN revenue ELSE -revenue END)
                 / (2 * revenue) / 10.0
       END                       AS margin_pct
FROM report
ORDER BY profit DESC, product, marketplace;
