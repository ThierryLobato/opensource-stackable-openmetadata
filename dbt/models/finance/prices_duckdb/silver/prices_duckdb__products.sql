-- Replace the star with typed, renamed columns once the source shape is known.
SELECT * EXCLUDE (_source_file)  -- noqa: AM04
FROM {{ ref('prices_duckdb__raw_products') }}
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WHERE
    _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('prices_duckdb__raw_products') }} AS loads
    )
QUALIFY ROW_NUMBER() OVER (PARTITION BY sku ORDER BY _dlt_id) = 1
