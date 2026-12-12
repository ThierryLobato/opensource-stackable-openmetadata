SELECT
    order_id,
    'trino' AS written_by,
    order_total * 2 AS order_total
FROM {{ source('spike_duck', 'duck_orders') }}
