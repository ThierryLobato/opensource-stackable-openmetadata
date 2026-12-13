SELECT
    CAST(id AS VARCHAR) AS order_id,
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(store_id AS VARCHAR) AS store_id,
    CAST(ordered_at AS TIMESTAMP) AS ordered_at,
    CAST(subtotal / 100 AS DECIMAL(18, 2)) AS subtotal,
    CAST(tax_paid / 100 AS DECIMAL(18, 2)) AS tax_paid,
    CAST(order_total / 100 AS DECIMAL(18, 2)) AS order_total,
    _dlt_load_id AS load_id,
    _loaded_at
FROM {{ ref('orders__raw_orders') }}
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WHERE
    _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('orders__raw_orders') }} AS loads
    )
QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) = 1
