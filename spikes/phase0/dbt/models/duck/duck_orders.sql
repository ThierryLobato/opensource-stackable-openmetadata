SELECT
    order_id,
    'duckdb' AS written_by,
    order_id * 10.5 AS order_total
FROM range(1, 4) AS t(order_id)
