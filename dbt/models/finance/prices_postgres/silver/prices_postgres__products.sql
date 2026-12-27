-- sqlfluff:dialect:postgres
-- Replace the star with typed, renamed columns once the source shape is known.
SELECT DISTINCT ON (landed.sku) landed.*  -- noqa: AM04
FROM {{ ref('prices_postgres__raw_products') }} AS landed
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WHERE
    landed._dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('prices_postgres__raw_products') }} AS loads
    )
ORDER BY landed.sku, landed._dlt_id
