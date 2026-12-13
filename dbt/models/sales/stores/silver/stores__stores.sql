-- sqlfluff:dialect:trino
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WITH ranked AS (
    SELECT
        _dlt_id,
        ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) AS load_rank
    FROM {{ ref('stores__raw_stores') }}
    WHERE _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('stores__raw_stores') }} AS loads
    )
)

SELECT
    CAST(landed.id AS VARCHAR) AS id,
    CAST(landed.name AS VARCHAR) AS name,
    CAST(landed.opened_at AS TIMESTAMP(6)) AS opened_at,
    CAST(landed.tax_rate AS DECIMAL(5, 4)) AS tax_rate,
    landed._dlt_load_id AS load_id,
    landed._loaded_at
FROM {{ ref('stores__raw_stores') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
