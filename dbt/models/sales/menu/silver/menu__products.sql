-- sqlfluff:dialect:sparksql
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        *,  -- noqa: AM04
        ROW_NUMBER() OVER (PARTITION BY sku ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('menu__raw_products') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('menu__raw_products') }} AS loads
    )
)

SELECT
    CAST(sku AS STRING) AS sku,
    CAST(name AS STRING) AS product_name,
    CAST(type AS STRING) AS product_type,
    CAST(description AS STRING) AS description,
    -- The source sends prices in cents.
    CAST(price / 100 AS DECIMAL(18, 2)) AS price,
    _dlt_load_id AS load_id,
    _loaded_at
FROM ranked
WHERE load_rank = 1
