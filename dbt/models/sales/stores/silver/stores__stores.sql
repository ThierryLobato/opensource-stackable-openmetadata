-- sqlfluff:dialect:trino
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        *,  -- noqa: AM04
        ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('stores__raw_stores') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('stores__raw_stores') }} AS loads
    )
)

SELECT
    CAST(id AS VARCHAR) AS id,
    CAST(name AS VARCHAR) AS name,
    CAST(opened_at AS TIMESTAMP(6)) AS opened_at,
    CAST(tax_rate AS DECIMAL(5, 4)) AS tax_rate,
    _dlt_load_id AS load_id,
    _loaded_at
FROM ranked
WHERE load_rank = 1
