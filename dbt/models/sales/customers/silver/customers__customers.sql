-- Replace the star with typed, renamed columns once the source shape is known.
SELECT * EXCLUDE (_source_file)  -- noqa: AM04
FROM {{ ref('customers__raw_customers') }}
-- The ingestion appends, so the same record arrives once per load; keep the latest.
QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_load_id DESC) = 1
