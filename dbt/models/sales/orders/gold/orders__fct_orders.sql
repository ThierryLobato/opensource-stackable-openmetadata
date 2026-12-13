SELECT
    CAST(order_id AS VARCHAR) AS order_id,
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(store_id AS VARCHAR) AS store_id,
    CAST(ordered_at AS TIMESTAMP) AS ordered_at,
    CAST(ordered_at AS DATE) AS order_date,
    CAST(subtotal AS DECIMAL(18, 2)) AS subtotal,
    CAST(tax_paid AS DECIMAL(18, 2)) AS tax_paid,
    CAST(order_total AS DECIMAL(18, 2)) AS order_total,
    _loaded_at
FROM {{ ref('orders__orders') }}
