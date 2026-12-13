SELECT
    CAST(id AS VARCHAR) AS customer_id,
    CAST(name AS VARCHAR) AS customer_name,
    _dlt_load_id AS load_id,
    _loaded_at
FROM {{ ref('customers__raw_customers') }}
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WHERE
    _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('customers__raw_customers') }} AS loads
    )
QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) = 1
