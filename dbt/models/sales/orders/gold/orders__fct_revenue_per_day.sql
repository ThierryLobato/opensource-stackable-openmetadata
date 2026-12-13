-- Revenue is defined here and nowhere else: net is before tax, gross is what was charged.
SELECT
    order_date,
    store_id,
    COUNT(*) AS order_count,
    CAST(SUM(subtotal) AS DECIMAL(18, 2)) AS net_revenue,
    CAST(SUM(order_total) AS DECIMAL(18, 2)) AS gross_revenue,
    MAX(_loaded_at) AS _loaded_at
FROM {{ ref('orders__fct_orders') }}
GROUP BY order_date, store_id
