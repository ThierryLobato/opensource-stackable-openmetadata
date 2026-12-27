-- sqlfluff:dialect:clickhouse
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        *,  -- noqa: AM04
        ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('product_sales__raw_items') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('product_sales__raw_items') }} AS loads
    )
)

SELECT
    CAST(ranked.id AS TEXT) AS item_id,
    CAST(ranked.order_id AS TEXT) AS order_id,
    CAST(ranked.sku AS TEXT) AS sku,
    ranked._dlt_load_id AS load_id,
    CAST(ranked._loaded_at AS TIMESTAMP) AS _loaded_at
FROM ranked
WHERE ranked.load_rank = 1
