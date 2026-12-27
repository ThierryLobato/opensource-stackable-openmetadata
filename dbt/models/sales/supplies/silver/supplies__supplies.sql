-- sqlfluff:dialect:postgres
-- One supply goes into several menu items; the source repeats it for each.
SELECT DISTINCT ON (landed.id, landed.sku)
    CAST(landed.id AS TEXT) AS id,
    CAST(landed.sku AS TEXT) AS sku,
    CAST(landed.name AS TEXT) AS name,  -- noqa: RF04
    CAST(landed.cost AS NUMERIC(18, 2)) AS cost,  -- noqa: RF04
    CAST(landed.perishable AS BOOLEAN) AS perishable,
    landed._dlt_load_id AS load_id,
    landed._loaded_at
FROM {{ ref('supplies__raw_supplies') }} AS landed
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WHERE
    landed._dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('supplies__raw_supplies') }} AS loads
    )
ORDER BY landed.id, landed.sku, landed._dlt_id
