SELECT
    CAST(id AS VARCHAR) AS order_id,
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(store_id AS VARCHAR) AS store_id,
    CAST(ordered_at AS TIMESTAMP) AS ordered_at,
    CAST(subtotal / 100 AS DECIMAL(18, 2)) AS subtotal,
    CAST(tax_paid / 100 AS DECIMAL(18, 2)) AS tax_paid,
    CAST(order_total / 100 AS DECIMAL(18, 2)) AS order_total,
    _dlt_load_id AS load_id
FROM {{ ref('orders__raw_orders') }}
-- The ingestion appends, so the same order arrives once per load; keep the latest.
QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_load_id DESC) = 1
