SELECT
    CAST(id AS VARCHAR) AS item_id,
    CAST(order_id AS VARCHAR) AS order_id,
    CAST(sku AS VARCHAR) AS sku,
    _dlt_load_id AS load_id,
    _loaded_at
FROM {{ ref('order_items__raw_items') }}
-- The landing zone keeps every load; silver is the latest one, so a record that is gone
-- at the source is gone here too.
WHERE
    _dlt_load_id = (
        SELECT MAX(loads._dlt_load_id) FROM {{ ref('order_items__raw_items') }} AS loads
    )
QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY _dlt_id) = 1
