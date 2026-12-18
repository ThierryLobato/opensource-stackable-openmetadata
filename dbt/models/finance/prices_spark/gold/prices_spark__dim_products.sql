-- sqlfluff:dialect:sparksql
-- The menu is a table of the domain sales, read straight from the lake. The catalog gives
-- this domain's pipeline that one table, because it may see all of its columns and rows.
SELECT
    products.*,  -- noqa: AM04
    menu.product_type AS menu_type
FROM {{ ref('prices_spark__products') }} AS products
LEFT JOIN {{ ref('menu__dim_products') }} AS menu ON products.sku = menu.sku
