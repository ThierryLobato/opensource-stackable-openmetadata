-- sqlfluff:dialect:postgres
-- Loads incrementally: rows are added and changed on sku, and the table stays the same table.
{{ config(materialized='incremental', unique_key='sku', incremental_strategy='merge') }}
-- The supplies are a table of the domain sales in the warehouse, read straight from it. This
-- domain's role holds a grant on that one table, because it may see all of its columns.
WITH supplies AS (
    SELECT
        sku,
        COUNT(*) AS supply_count
    FROM {{ ref('supplies__dim_supplies') }}
    GROUP BY sku
)

SELECT
    products.*,  -- noqa: AM04
    COALESCE(supplies.supply_count, 0) AS supply_count
FROM {{ ref('prices_postgres__products') }} AS products
LEFT JOIN supplies ON products.sku = supplies.sku
