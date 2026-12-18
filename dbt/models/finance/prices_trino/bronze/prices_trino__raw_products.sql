-- sqlfluff:dialect:trino
{{ config(pre_hook="{{ declare_landing_table('landing_prices_trino', 'products') }}") }}

-- Trino reads the columns that sources.yml declares for the landing table.
SELECT
    landed.*,  -- noqa: AM04
    landed."$path" AS _source_file,
    -- The load id is the moment the ingestion started, in seconds since 1970.
    CAST(FROM_UNIXTIME(CAST(landed._dlt_load_id AS DOUBLE)) AS TIMESTAMP(6)) AS _loaded_at
FROM {{ landing_table('landing_prices_trino', 'products') }} AS landed
