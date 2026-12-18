-- sqlfluff:dialect:postgres
SELECT
    CAST(id AS TEXT) || '-' || CAST(sku AS TEXT) AS supply_key,
    CAST(id AS TEXT) AS supply_id,
    CAST(sku AS TEXT) AS sku,
    CAST(name AS TEXT) AS supply_name,
    -- The source sends costs in cents.
    CAST(cost / 100 AS NUMERIC(18, 2)) AS cost,  -- noqa: RF04
    CAST(perishable AS BOOLEAN) AS is_perishable,
    _loaded_at
FROM {{ ref('supplies__supplies') }}
