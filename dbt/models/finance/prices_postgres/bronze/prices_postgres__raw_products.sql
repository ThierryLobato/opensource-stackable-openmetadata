-- sqlfluff:dialect:postgres
{{ config(pre_hook="SELECT landing.load('prices_postgres', 'products')") }}

-- The loading function copies every column that lands and adds the file a row came from.
SELECT
    landed.*,  -- noqa: AM04
    -- The load id is the moment the ingestion started, in seconds since 1970.
    CAST(
        TO_TIMESTAMP(CAST(landed._dlt_load_id AS DOUBLE PRECISION)) AT TIME ZONE 'UTC' AS TIMESTAMP
    ) AS _loaded_at
FROM {{ source('landing_prices_postgres', 'products') }} AS landed
