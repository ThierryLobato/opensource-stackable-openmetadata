-- sqlfluff:dialect:trino
-- The ingestion appends, so the same record arrives once per load; keep the latest.
WITH ranked AS (
    SELECT
        _dlt_id,
        ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_load_id DESC) AS load_rank
    FROM {{ ref('stores__raw_stores') }}
)

SELECT
    CAST(landed.id AS VARCHAR) AS id,
    CAST(landed.name AS VARCHAR) AS name,
    CAST(landed.opened_at AS TIMESTAMP(6)) AS opened_at,
    CAST(landed.tax_rate AS DECIMAL(5, 4)) AS tax_rate,
    landed._dlt_load_id AS load_id
FROM {{ ref('stores__raw_stores') }} AS landed
INNER JOIN ranked ON landed._dlt_id = ranked._dlt_id
WHERE ranked.load_rank = 1
