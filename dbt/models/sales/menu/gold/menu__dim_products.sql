-- sqlfluff:dialect:sparksql
SELECT
    CAST(sku AS STRING) AS sku,
    CAST(product_name AS STRING) AS product_name,
    CAST(product_type AS STRING) AS product_type,
    CAST(description AS STRING) AS description,
    CAST(price AS DECIMAL(18, 2)) AS price,
    _loaded_at
FROM {{ ref('menu__products') }}
