-- sqlfluff:dialect:sparksql
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        _dlt_id,
        ROW_NUMBER() OVER (PARTITION BY sku ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('menu__raw_products') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('menu__raw_products') }} AS loads
    )
)

SELECT
    CAST(landed.sku AS STRING) AS sku,
    CAST(landed.name AS STRING) AS product_name,
    CAST(landed.type AS STRING) AS product_type,
    CAST(landed.description AS STRING) AS description,
    -- The source sends prices in cents.
    CAST(landed.price / 100 AS DECIMAL(18, 2)) AS price,
    landed._dlt_load_id AS load_id,
    landed._loaded_at
FROM {{ ref('menu__raw_products') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
