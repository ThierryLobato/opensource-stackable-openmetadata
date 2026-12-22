"""Runs in an Airflow container or in a pod on the cluster: prove that the role a domain has in
Postgres makes tables in that domain and nothing that reads elsewhere.

Uses the role the access sync hands the domain sales. Every attempt is rolled back.

Prints what went wrong and exits non-zero if an expectation fails.
"""

import json
import os
import subprocess
import sys

import psycopg

PROBE = "sales__gold._access_probe"


def identity() -> dict[str, str]:
    # On the cluster the role comes from a Secret, not from Airflow.
    if "WAREHOUSE_USER" in os.environ:
        return {
            "host": os.environ["WAREHOUSE_HOST"],
            "login": os.environ["WAREHOUSE_USER"],
            "password": os.environ["WAREHOUSE_PASSWORD"],
        }
    command = ["airflow", "connections", "get", "warehouse_sales", "-o", "json"]
    lines = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
    return json.loads(next(line for line in reversed(lines) if line.startswith("[")))[0]


def attempt(connection: psycopg.Connection, statement: str) -> str:
    """The code of the error, empty if there was none."""
    try:
        connection.execute(statement)
    except psycopg.Error as error:
        return error.sqlstate or "unknown"
    finally:
        connection.rollback()
    return ""


def main() -> int:
    role = identity()
    refused = {
        "makes a view": f"CREATE VIEW {PROBE} AS SELECT 1 AS id",
        "makes a materialized view": f"CREATE MATERIALIZED VIEW {PROBE} AS SELECT 1 AS id",
        "makes a function": (
            f"CREATE FUNCTION {PROBE}() RETURNS integer LANGUAGE sql AS 'SELECT 1'"
        ),
        "gives its rights away": "GRANT USAGE ON SCHEMA sales__gold TO PUBLIC",
        "makes a table in the gold of finance": "CREATE TABLE finance__gold._access_probe (id int)",
        "becomes the loader": "SET ROLE landing_loader",
    }
    failures = []
    with psycopg.connect(
        host=role["host"], dbname="warehouse", user=role["login"], password=role["password"]
    ) as connection:
        if code := attempt(connection, f"CREATE TABLE {PROBE} AS SELECT 1 AS id"):
            failures.append(f"expected that the domain makes a table in its own gold: code {code}")
        for name, statement in refused.items():
            code = attempt(connection, statement)
            if code != "42501":
                failures.append(f"the domain {name}: code {code or 'none'}")
    print("\n".join(f"warehouse: {failure}" for failure in failures))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
