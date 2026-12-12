"""Runs in a pod on the cluster: write a few rows as the sales pipeline, so the access
check has tables to read. The cluster has no Airflow yet, so no product has run there;
these tables have the columns the check looks at and nothing else.
"""

import os

from trino_access import BROOKLYN, CUSTOMERS, ORDERS, PHILADELPHIA, SILVER, run, service_token

STATEMENTS = (
    f"DROP TABLE IF EXISTS {SILVER}",
    f"DROP TABLE IF EXISTS {CUSTOMERS}",
    f"DROP TABLE IF EXISTS {ORDERS}",
    f"CREATE TABLE {SILVER} AS SELECT 'c1' AS id, 'Ada' AS name",
    f"CREATE TABLE {CUSTOMERS} AS SELECT * FROM (VALUES ('c1', 'Ada', 'x1'), ('c2', 'Bo', 'x2'))"
    " AS t (id, name, _dlt_id)",
    f"CREATE TABLE {ORDERS} AS SELECT * FROM (VALUES ('o1', '{PHILADELPHIA}'),"
    f" ('o2', '{PHILADELPHIA}'), ('o3', '{BROOKLYN}')) AS t (order_id, store_id)",
)

if __name__ == "__main__":
    sales = service_token()
    for statement in STATEMENTS:
        run(sales, statement)
    print(f"wrote sample rows through {os.environ['TRINO_HOST']}")
