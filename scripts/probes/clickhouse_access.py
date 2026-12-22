"""Runs in an Airflow container or in a pod on the cluster: prove that the user a domain has
in ClickHouse stops at that domain, in its databases and in the landing zone.

Uses the user the access sync hands the domain sales, and tries it on what is of finance.

Prints what went wrong and exits non-zero if an expectation fails.
"""

import json
import os
import subprocess
import sys

import requests

# No right to it, and an address the server may not reach.
REFUSED = {"497", "491"}
# What the object store answers, passed on by ClickHouse: no right to it, or no such name.
STORE_REFUSES = ("AccessDenied", "Access Denied", "InvalidResourceName")
OBJECTS = f"{os.environ['S3_ENDPOINT']}/{os.environ['LANDING_BUCKET']}"
PROBE = "sales__gold._access_probe"


def identity() -> dict[str, str]:
    # On the cluster the user comes from a Secret, not from Airflow.
    if "CLICKHOUSE_USER" in os.environ:
        return {
            "host": os.environ["CLICKHOUSE_HOST"],
            "login": os.environ["CLICKHOUSE_USER"],
            "password": os.environ["CLICKHOUSE_PASSWORD"],
        }
    command = ["airflow", "connections", "get", "clickhouse_sales", "-o", "json"]
    lines = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
    return json.loads(next(line for line in reversed(lines) if line.startswith("[")))[0]


USER = identity()


def ask(statement: str) -> tuple[str, str]:
    """The code of the error, empty if there was none, and what the server answered."""
    response = requests.post(
        f"http://{USER['host']}:8123/",
        data=statement.encode(),
        headers={"X-ClickHouse-User": USER["login"], "X-ClickHouse-Key": USER["password"]},
        timeout=30,
    )
    return response.headers.get("X-ClickHouse-Exception-Code", ""), response.text.strip()


def landing(collection: str, rest: str) -> str:
    return f"SELECT count() FROM s3({collection}, {rest}, format = 'RawBLOB')"


def main() -> int:
    allowed = {
        "makes a table in its own gold": (
            f"CREATE OR REPLACE TABLE {PROBE} (id Int8) ENGINE = MergeTree ORDER BY id"
        ),
        "writes to its own table": f"INSERT INTO {PROBE} VALUES (1)",
        "reads its own table": f"SELECT count() FROM {PROBE}",
        "removes its own table": f"DROP TABLE {PROBE}",
    }
    refused = {
        "makes a table in the gold of finance": (
            "CREATE TABLE finance__gold._access_probe (id Int8) ENGINE = MergeTree ORDER BY id"
        ),
        "makes a table that reads other tables": (
            "CREATE TABLE sales__gold._access_probe_merge (id Int8) "
            "ENGINE = Merge('finance__gold', '.*')"
        ),
        "reads the landing zone of finance": landing("landing_finance", "filename = '*'"),
        "points its own landing key at finance": landing(
            "landing_sales", f"url = '{OBJECTS}/finance/*'"
        ),
        "climbs out of its own landing folder": landing(
            "landing_sales", "filename = '../finance/*'"
        ),
        "writes to the landing zone": (
            "INSERT INTO FUNCTION s3(landing_sales, filename = '_probe', format = 'RawBLOB') "
            "SELECT 'x'"
        ),
        "reads an address other than the object store": (
            "SELECT * FROM s3('http://keycloak:8080/bucket/object', NOSIGN, 'RawBLOB')"
        ),
        "opens a web address": "SELECT * FROM url('http://s3:9000/', 'RawBLOB')",
        "reads a file of the server": "SELECT * FROM file('*', 'RawBLOB')",
        "opens another database server": "SELECT * FROM remote('localhost', 'system.one')",
        "makes a user": "CREATE USER _access_probe",
        "gives its rights away": "GRANT SELECT ON sales__gold.* TO domain_finance",
        "makes a database": "CREATE DATABASE _access_probe",
        "reads who the users are": "SELECT count() FROM system.users",
        "reads the log of everyone's queries": "SELECT count() FROM system.query_log",
    }
    failures = []
    for name, statement in allowed.items():
        code, answer = ask(statement)
        if code:
            failures.append(f"expected that the domain {name}: {answer[:200]}")
    for name, statement in refused.items():
        code, answer = ask(statement)
        if code not in REFUSED and not (code == "499" and any(map(answer.count, STORE_REFUSES))):
            failures.append(f"the domain {name}: code {code or 'none'}, {answer[:200]}")
    code, answer = ask("SELECT collection FROM system.named_collections")
    if not code and answer and "[HIDDEN]" not in answer:
        failures.append("the domain sees the key in its landing collection")
    print("\n".join(f"clickhouse: {failure}" for failure in failures))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
