-- sqlfluff:dialect:sparksql
-- Bronze takes every column that lands, so new source fields arrive without a model change.
SELECT
    landed.*,  -- noqa: AM04
    landed._metadata.file_path AS _source_file,
    -- The load id is the moment the ingestion started, in seconds since 1970.
    -- Without a time zone, as on the other engines; the session works in UTC.
    CAST(TIMESTAMP_SECONDS(CAST(landed._dlt_load_id AS DOUBLE)) AS TIMESTAMP_NTZ) AS _loaded_at
FROM {{ source('landing_prices_spark', 'products') }} AS landed
