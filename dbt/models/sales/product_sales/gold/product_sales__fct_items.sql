-- sqlfluff:dialect:clickhouse
-- Sorted on what it is totalled by, so a total per item reads only the rows of that item.
{{ config(order_by='(sku, item_id)') }}
SELECT
    item_id,
    order_id,
    sku,
    _loaded_at
FROM {{ ref('product_sales__items') }}
