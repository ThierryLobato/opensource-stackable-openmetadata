SELECT
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(customer_name AS VARCHAR) AS customer_name,
    _loaded_at
FROM {{ ref('customers__customers') }}
