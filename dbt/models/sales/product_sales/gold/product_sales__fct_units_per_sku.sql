-- sqlfluff:dialect:clickhouse
{{ config(order_by='sku') }}
SELECT
    sku,
    CAST(COUNT(*) AS BIGINT) AS units_sold,
    CAST(COUNT(DISTINCT order_id) AS BIGINT) AS order_count,
    MAX(_loaded_at) AS _loaded_at
FROM {{ ref('product_sales__items') }}
GROUP BY sku
