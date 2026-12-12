-- Bronze takes every column that lands, so new source fields arrive without a model change.
SELECT
    * EXCLUDE (filename),  -- noqa: AM04
    filename AS _source_file
FROM {{ source('landing_customers', 'customers') }}
