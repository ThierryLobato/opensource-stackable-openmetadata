-- sqlfluff:dialect:clickhouse
-- Bronze takes every column that lands, so new source fields arrive without a model change.
SELECT
    landed.*,  -- noqa: AM04
    landed._path AS _source_file,
    -- The load id is the moment the ingestion started, in seconds since 1970.
    toDateTime(toFloat64(landed._dlt_load_id)) AS _loaded_at  -- noqa: CP03
FROM {{ landing_files('landing_prices_clickhouse', 'products') }} AS landed
