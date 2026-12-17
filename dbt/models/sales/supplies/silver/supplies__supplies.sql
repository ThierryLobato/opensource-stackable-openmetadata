-- sqlfluff:dialect:postgres
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        _dlt_id,
        -- One supply goes into several menu items; the source repeats it for each.
        ROW_NUMBER() OVER (PARTITION BY id, sku ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('supplies__raw_supplies') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('supplies__raw_supplies') }} AS loads
    )
)

SELECT
    CAST(landed.id AS TEXT) AS supply_id,
    CAST(landed.sku AS TEXT) AS sku,
    CAST(landed.name AS TEXT) AS supply_name,
    -- The source sends costs in cents.
    CAST(landed.cost / 100 AS NUMERIC(18, 2)) AS cost,  -- noqa: RF04
    CAST(landed.perishable AS BOOLEAN) AS is_perishable,
    landed._dlt_load_id AS load_id,
    landed._loaded_at
FROM {{ ref('supplies__raw_supplies') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
