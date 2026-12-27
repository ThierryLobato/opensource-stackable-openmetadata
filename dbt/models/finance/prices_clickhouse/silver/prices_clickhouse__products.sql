-- sqlfluff:dialect:clickhouse
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        *,  -- noqa: AM04
        ROW_NUMBER() OVER (PARTITION BY sku ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('prices_clickhouse__raw_products') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('prices_clickhouse__raw_products') }} AS loads
    )
)

-- Replace the star with typed, renamed columns once the source shape is known.
SELECT * EXCEPT (load_rank)  -- noqa: AM04
FROM ranked
WHERE load_rank = 1
