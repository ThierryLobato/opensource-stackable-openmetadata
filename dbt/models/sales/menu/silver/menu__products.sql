-- sqlfluff:dialect:sparksql
-- The ingestion appends, so the same record arrives once per load; keep the latest.
WITH ranked AS (
    SELECT
        _dlt_id,
        ROW_NUMBER() OVER (PARTITION BY sku ORDER BY _dlt_load_id DESC) AS load_rank
    FROM {{ ref('menu__raw_products') }}
)

SELECT
    CAST(landed.sku AS STRING) AS sku,
    CAST(landed.name AS STRING) AS product_name,
    CAST(landed.type AS STRING) AS product_type,
    CAST(landed.description AS STRING) AS description,
    -- The source sends prices in cents.
    CAST(landed.price / 100 AS DECIMAL(18, 2)) AS price,
    landed._dlt_load_id AS load_id
FROM {{ ref('menu__raw_products') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
