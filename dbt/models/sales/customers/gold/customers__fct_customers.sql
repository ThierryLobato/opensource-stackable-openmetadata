-- Replace the star with explicit casts to the types in the data contract.
SELECT *  -- noqa: AM04
FROM {{ ref('customers__customers') }}
