-- Two other products, one built by Spark; the shared catalog makes both readable here.
-- The source sends every line it has, the orders product a window of orders; a line is
-- kept when its order is in that window.
SELECT
    CAST(items.item_id AS VARCHAR) AS item_id,
    CAST(items.order_id AS VARCHAR) AS order_id,
    CAST(orders.store_id AS VARCHAR) AS store_id,
    CAST(orders.order_date AS DATE) AS order_date,
    CAST(items.sku AS VARCHAR) AS sku,
    CAST(menu.product_name AS VARCHAR) AS product_name,
    CAST(menu.product_type AS VARCHAR) AS product_type,
    CAST(menu.price AS DECIMAL(18, 2)) AS list_price,
    items._loaded_at
FROM {{ ref('order_items__items') }} AS items
INNER JOIN {{ ref('orders__fct_orders') }} AS orders ON items.order_id = orders.order_id
LEFT JOIN {{ ref('menu__dim_products') }} AS menu ON items.sku = menu.sku
