-- sqlfluff:dialect:trino
SELECT
    CAST(id AS VARCHAR) AS store_id,
    CAST(name AS VARCHAR) AS store_name,
    CAST(opened_at AS DATE) AS opened_date,
    CAST(tax_rate AS DECIMAL(5, 4)) AS tax_rate,
    _loaded_at
FROM {{ ref('stores__stores') }}
