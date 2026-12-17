-- sqlfluff:dialect:postgres
SELECT
    supply_id || '-' || sku AS supply_key,
    supply_id,
    sku,
    supply_name,
    cost,
    is_perishable,
    _loaded_at
FROM {{ ref('supplies__supplies') }}
