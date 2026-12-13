"""Runs in an Airflow container or in a pod on the cluster: prove what Trino lets each
kind of user do.

Uses the example realm: the pipeline identity of sales, and the people anna (consumer of
sales, orders of the Philadelphia store), bob (consumer of sales who may see confidential
columns and the orders of all stores), frank (consumer of sales, orders of the Brooklyn
store) and carol (consumer of finance).

Prints what went wrong and exits non-zero if an expectation fails.
"""

import base64
import json
import os
import subprocess
import sys

import requests
import trino

HOST, PORT, CA = os.environ["TRINO_HOST"], int(os.environ["TRINO_PORT"]), os.environ["TRINO_CA"]
CUSTOMERS = "lake.sales__gold.customers__fct_customers"
SILVER = "lake.sales__silver.customers__customers"
ORDERS = "lake.sales__gold.orders__fct_orders"
PHILADELPHIA = "4b6c2304-2b9e-41e4-942a-cf11a1819378"
BROOKLYN = "40e6ddd6-b8f6-4e17-8bd6-5e53966809d2"


def service_token() -> str:
    # On the cluster the pipeline identity comes from a Secret, not from Airflow.
    if "SERVICE_CLIENT_ID" in os.environ:
        return token(
            grant_type="client_credentials",
            client_id=os.environ["SERVICE_CLIENT_ID"],
            client_secret=os.environ["SERVICE_CLIENT_SECRET"],
        )
    command = ["airflow", "connections", "get", "domain_sales", "-o", "json"]
    connection = json.loads(
        subprocess.run(command, capture_output=True, text=True, check=True).stdout
    )[0]
    return token(
        grant_type="client_credentials",
        client_id=connection["login"],
        client_secret=connection["password"],
    )


def person_token(name: str) -> str:
    return token(
        grant_type="password",
        client_id="trino-cli",
        username=name,
        password=os.environ["DEMO_USER_PASSWORD"],
    )


def token(**form: str) -> str:
    response = requests.post(os.environ["LAKE_TOKEN_URI"], data=form, timeout=30)
    response.raise_for_status()
    return response.json()["access_token"]


def run(access_token: str, sql: str) -> list[list[object]]:
    claims = access_token.split(".")[1]
    user = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))[
        "preferred_username"
    ]
    connection = trino.dbapi.connect(
        host=HOST,
        port=PORT,
        user=user,
        http_scheme="https",
        verify=CA,
        auth=trino.auth.JWTAuthentication(access_token),
    )
    cursor = connection.cursor()
    cursor.execute(sql)
    return cursor.fetchall()


def refused(access_token: str, sql: str) -> bool:
    try:
        run(access_token, sql)
    except trino.exceptions.TrinoUserError:
        return True
    return False


def denied(access_token: str, sql: str) -> bool:
    """Refused by the access rules, not for any other reason."""
    try:
        run(access_token, sql)
    except trino.exceptions.TrinoUserError as error:
        return "Access Denied" in error.message
    return False


def main() -> int:
    failures: list[str] = []

    def expect(condition: bool, otherwise: str) -> None:
        if not condition:
            failures.append(otherwise)

    statement = f"https://{HOST}:{PORT}/v1/statement"
    anonymous = requests.post(statement, data="SELECT 1", verify=CA, timeout=30).status_code
    expect(anonymous == 401, f"a query without a token got {anonymous}, expected 401")
    try:
        plain = requests.post(
            f"http://{HOST}:8080/v1/statement",
            data="SELECT 1",
            headers={"X-Trino-User": "anyone"},
            timeout=30,
        ).status_code
    except requests.ConnectionError:
        plain = 403  # no plain port at all
    expect(plain in (401, 403), f"a query over plain HTTP got {plain}, expected a refusal")

    sales, anna, bob, carol, frank = (
        service_token(),
        person_token("anna"),
        person_token("bob"),
        person_token("carol"),
        person_token("frank"),
    )
    expect(
        refused(sales, "CREATE TABLE lake.finance__gold.access_probe (id INT)"),
        "the sales pipeline can create a table in finance",
    )
    expect(
        refused(anna, "CREATE TABLE lake.sales__gold.access_probe (id INT)"),
        "a consumer can create a table",
    )
    expect(refused(carol, f"SELECT count(*) FROM {CUSTOMERS}"), "a finance consumer reads sales")

    if not run(sales, "SHOW TABLES FROM lake.sales__gold LIKE 'customers__fct_customers'"):
        print("partly checked: run the DAG sales__customers once to check reading and masking")
        print("\n".join(failures))
        return 1 if failures else 0

    counts = "SELECT count(*), count(id), count(name) FROM " + CUSTOMERS
    rows, ids, names = run(sales, counts)[0]
    expect(rows > 0 and names == rows, "the owner does not see the confidential column")
    rows, ids, names = run(anna, counts)[0]
    expect(rows > 0 and ids == rows, "a consumer cannot read the gold table of her domain")
    expect(names == 0, "a consumer without the group sees the confidential column")
    rows, ids, names = run(bob, counts)[0]
    expect(names == rows, "a consumer with the group does not see the confidential column")
    expect(
        run(anna, f"SELECT count(_dlt_id) FROM {CUSTOMERS}")[0][0] == 0,
        "a consumer sees a column that is not in the contract",
    )
    expect(refused(anna, f"SELECT count(*) FROM {SILVER}"), "a consumer reads silver")
    expect(refused(anna, f"DELETE FROM {CUSTOMERS}"), "a consumer can delete rows")

    # Two ways around the masks: a table's metadata tables and the function that reads
    # its changes. The function is closed to everyone, the owner included.
    snapshots = f'{CUSTOMERS.rsplit(".", 1)[0]}."{CUSTOMERS.rsplit(".", 1)[1]}$snapshots"'
    snapshot = run(sales, f"SELECT max(snapshot_id) FROM {snapshots}")[0][0]
    expect(denied(anna, f"SELECT count(*) FROM {snapshots}"), "a consumer reads a metadata table")
    schema, table = CUSTOMERS.split(".")[1:]
    changes = (
        "SELECT count(name) FROM "
        f"TABLE(lake.system.table_changes('{schema}', '{table}', {snapshot}, {snapshot}))"
    )
    expect(denied(anna, changes), "a consumer reads a table's changes, which are not masked")
    expect(denied(sales, changes), "the function that reads a table's changes is open")

    if not run(sales, "SHOW TABLES FROM lake.sales__gold LIKE 'orders__fct_orders'"):
        print("partly checked: run the DAG sales__orders once to check row filters")
        print("\n".join(failures))
        return 1 if failures else 0

    def orders(access_token: str, store: str | None = None) -> int:
        where = f" WHERE store_id = '{store}'" if store else ""
        return run(access_token, f"SELECT count(*) FROM {ORDERS}{where}")[0][0]

    everything = orders(sales)
    expect(everything > 0, "the owner sees no orders")
    expect(orders(bob) == everything, "a consumer with the group for all rows misses orders")
    expect(
        orders(anna) == orders(sales, PHILADELPHIA),
        "a consumer does not see exactly the orders of her store",
    )
    expect(
        orders(frank) == orders(sales, BROOKLYN),
        "a consumer does not see exactly the orders of his store",
    )
    expect(
        orders(frank, PHILADELPHIA) == 0,
        "a consumer sees the orders of a store he has no group for",
    )

    print("\n".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
