-- sqlfluff:dialect:clickhouse
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        _dlt_id,
        ROW_NUMBER() OVER (PARTITION BY sku ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('prices_clickhouse__raw_products') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('prices_clickhouse__raw_products') }} AS loads
    )
)

-- Replace the star with typed, renamed columns once the source shape is known.
SELECT landed.*  -- noqa: AM04
FROM {{ ref('prices_clickhouse__raw_products') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
