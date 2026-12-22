-- sqlfluff:dialect:clickhouse
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        _dlt_id,
        ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('product_sales__raw_items') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('product_sales__raw_items') }} AS loads
    )
)

SELECT
    CAST(landed.id AS TEXT) AS item_id,
    CAST(landed.order_id AS TEXT) AS order_id,
    CAST(landed.sku AS TEXT) AS sku,
    landed._dlt_load_id AS load_id,
    CAST(landed._loaded_at AS TIMESTAMP) AS _loaded_at
FROM {{ ref('product_sales__raw_items') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
