-- sqlfluff:dialect:clickhouse
-- Loads incrementally: rows are added and changed on sku in a copy of the table, which then
-- takes its place in one step, so a reader never sees a table that is half loaded.
{{ config(materialized='incremental', unique_key='sku', incremental_strategy='legacy') }}
-- The sales are a table of the domain sales in ClickHouse, read straight from it. This
-- domain's user holds a grant on that one table, because it may see all of its columns.
SELECT
    products.*,  -- noqa: AM04
    COALESCE(sales.units_sold, 0) AS units_sold
FROM {{ ref('prices_clickhouse__products') }} AS products
LEFT JOIN {{ ref('product_sales__fct_units_per_sku') }} AS sales ON products.sku = sales.sku
