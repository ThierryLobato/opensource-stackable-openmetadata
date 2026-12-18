-- Bronze takes every column that lands, so new source fields arrive without a model change.
SELECT
    * EXCLUDE (filename),  -- noqa: AM04
    filename AS _source_file,
    -- The load id is the moment the ingestion started, in seconds since 1970.
    CAST(TO_TIMESTAMP(CAST(_dlt_load_id AS DOUBLE)) AS TIMESTAMP) AS _loaded_at
FROM {{ source('landing_prices_duckdb', 'products') }}
