SELECT
    order_id,
    'spark' AS written_by,
    order_total + 1 AS order_total
FROM {{ source('spike_trino', 'trino_orders') }}
