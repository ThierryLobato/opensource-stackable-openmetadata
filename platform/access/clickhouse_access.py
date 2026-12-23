"""What the access sync gives and takes away in ClickHouse, where the products on it live.

Every domain has a user that owns the three databases of that domain and no others, and a
named collection with the domain's temporary read key, which stops at the domain's own part
of the landing zone. The user may read files with the collection and cannot see the key in it.
The contract tests of a domain have a user of their own, which only reads its gold.
"""

import hashlib
import hmac
import json
import os
import re
from collections.abc import Iterable

import requests

from vend import naming, policy

HOST = os.environ.get("CLICKHOUSE_HOST", "clickhouse")
ADMIN = "platform"
STORE = "clickhouse"
USER = re.compile(rf"^(?:domain|test)_(?P<domain>{naming.NAME})$")
TRINO_READER = "trino_reader"
CATALOG_READER = "catalog_reader"
# On its own databases a domain may do what dbt needs to build a table, and give no rights.
# CREATE TABLE brings CREATE VIEW with it, whether it is named or not; see close_strays.
BUILDS = "SHOW, SELECT, INSERT, ALTER, CREATE TABLE, DROP TABLE, DROP VIEW, TRUNCATE, OPTIMIZE"
# A right someone holds on a gold database or a table in it.
GOLD_RIGHTS = """
    SELECT DISTINCT database, ifNull(table, ''), coalesce(user_name, role_name)
    FROM system.grants
    WHERE endsWith(ifNull(database, ''), '__gold') AND NOT is_partial_revoke
"""


def literal(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def run(statement: str) -> list[list[str]]:
    """Run one statement as the platform's own user; returns the rows of a SELECT."""
    response = requests.post(
        f"http://{HOST}:8123/",
        params={"default_format": "JSONCompactEachRow"},
        data=statement.encode(),
        headers={
            "X-ClickHouse-User": ADMIN,
            "X-ClickHouse-Key": os.environ["CLICKHOUSE_ADMIN_PASSWORD"],
        },
        timeout=30,
    )
    if not response.ok:
        # A statement can hold a password or a key, and an error can quote the statement.
        code = response.headers.get("X-ClickHouse-Exception-Code", response.status_code)
        what = " ".join(statement.split()[:3])
        raise RuntimeError(f"clickhouse: {what} failed with code {code}")
    return [json.loads(line) for line in response.text.splitlines()]


def ensure_user(name: str, password: str, settings: str) -> None:
    run(f"CREATE USER IF NOT EXISTS {name}")
    run(
        f"ALTER USER {name} IDENTIFIED WITH sha256_password BY {literal(password)} HOST ANY "
        f"SETTINGS {settings}"
    )


def catalog_connection() -> dict[str, str]:
    return {
        "login": CATALOG_READER,
        "password": os.environ["CLICKHOUSE_CATALOG_PASSWORD"],
        "host": HOST,
    }


def ensure_readers() -> None:
    """The users of Trino and the catalog."""
    # 2 allows a client to change settings for its own query, and nothing to be written.
    ensure_user(TRINO_READER, os.environ["CLICKHOUSE_TRINO_PASSWORD"], "readonly = 2")
    ensure_user(CATALOG_READER, os.environ["CLICKHOUSE_CATALOG_PASSWORD"], "readonly = 2")


def derived_password(name: str) -> str:
    return hmac.new(
        os.environ["CLICKHOUSE_ROLE_KEY"].encode(), name.encode(), hashlib.sha256
    ).hexdigest()


def connections(domain: str) -> dict[str, dict[str, str]]:
    """The logins of the domain's two users, of its pipeline and of its contract test. They
    follow from a key, so ClickHouse need not answer."""
    return {
        naming.store_connection(STORE, domain, kind): {
            "login": f"{kind}_{domain}",
            "password": derived_password(f"{kind}_{domain}"),
            "host": HOST,
        }
        for kind in ("domain", "test")
    }


def domain_users(domain: str, landing_key: dict[str, str]) -> None:
    """The domain's users, databases and landing key in ClickHouse."""
    name, test_name = f"domain_{domain}", f"test_{domain}"
    ensure_user(name, derived_password(name), "readonly = 0")
    ensure_user(test_name, derived_password(test_name), "readonly = 2")
    for layer in naming.LAYERS:
        database = naming.schema(domain, layer)
        run(f"CREATE DATABASE IF NOT EXISTS {database}")
        run(f"GRANT {BUILDS} ON {database}.* TO {name}")
        # The catalog lists what there is and reads none of it.
        run(f"GRANT SHOW ON {database}.* TO {CATALOG_READER}")
    run(f"GRANT TABLE ENGINE ON MergeTree TO {name}")
    gold = naming.schema(domain, "gold")
    run(f"GRANT SELECT ON {gold}.* TO {test_name}")
    # On the whole database this would give back what close_strays took.
    if not any(database == gold for database, _ in strays()):
        run(f"GRANT SELECT ON {gold}.* TO {TRINO_READER}")

    collection = f"landing_{domain}"
    bucket = f"{os.environ['S3_ENDPOINT']}/{os.environ['LANDING_BUCKET']}"
    values = {
        "url": f"{bucket}/{naming.landing_prefix(domain)}/",
        "access_key_id": landing_key["login"],
        "secret_access_key": landing_key["password"],
        "session_token": json.loads(landing_key["extra"])["session_token"],
    }
    settings = ", ".join(f"{key} = {literal(value)}" for key, value in values.items())
    run(f"CREATE NAMED COLLECTION IF NOT EXISTS {collection} AS {settings}")
    # A fresh key every round: the one before ends by itself.
    run(f"ALTER NAMED COLLECTION {collection} SET {settings}")
    run(f"GRANT NAMED COLLECTION ON {collection} TO {name}")
    run(f"GRANT READ ON S3 TO {name}")
    run(f"GRANT CREATE TEMPORARY TABLE ON *.* TO {name}")


def retire_users(current: set[str]) -> None:
    """End the login and the landing key of every domain that is gone; its tables stay."""
    for (name,) in run("SELECT name FROM system.users WHERE NOT has(host_names, 'none.invalid')"):
        match = USER.match(name)
        if match and match["domain"] not in current:
            run(f"ALTER USER {name} HOST NAME 'none.invalid'")
            run(f"DROP NAMED COLLECTION IF EXISTS landing_{match['domain']}")
            print(f"clickhouse: user {name} can no longer log in, its domain is gone")


def strays() -> list[list[str]]:
    """What stands in a gold database and is not a plain table."""
    return run(
        "SELECT database, name FROM system.tables "
        "WHERE endsWith(database, '__gold') AND engine != 'MergeTree' ORDER BY database, name"
    )


def close_strays() -> list[str]:
    """Take from Trino everything in gold that is not a plain table; returns what it found.

    A view, and a table made AS merge(...), reads with the rights of whoever queries it, and
    Trino's user reads the gold of every domain. Who may create a table may create these, so
    ClickHouse cannot forbid them and they are closed afterwards, every round.
    """
    found = []
    for database, table in strays():
        name = table.replace("\\", "\\\\").replace("`", "\\`")
        run(f"REVOKE SELECT ON {database}.`{name}` FROM {TRINO_READER}")
        print(f"clickhouse: {database}.{table} is not a plain table: Trino does not read it")
        found.append(f"{database}.{table}")
    return found


def _outsiders() -> set[policy.Right]:
    return {(d, t, who) for d, t, who in run(GOLD_RIGHTS) if policy.outsider(d, who)}


def _report(rights: Iterable[policy.Right], said: str) -> None:
    for database, table, who in sorted(rights):
        print(f"clickhouse: {who} {said} {database}.{table or '*'}")


def share_tables(wanted: set[policy.Right], withdraw: bool) -> list[str]:
    """SELECT per gold table to the user of another domain, and no other right to anyone.

    A right goes by the name of a table, so it stays when the table is built anew. It can
    also be there before the table is, which is why only tables that exist are shared.
    """
    tables = {
        (database, table)
        for database, table in run(
            "SELECT database, name FROM system.tables WHERE endsWith(database, '__gold')"
        )
    }
    users = {name for (name,) in run("SELECT name FROM system.users")}
    wanted = {(d, t, who) for d, t, who in wanted if (d, t) in tables and who in users}
    give, take = policy.reconcile(_outsiders(), wanted, withdraw)
    failed = []
    for rights, statement in (
        (take, "REVOKE ALL ON {} FROM {}"),
        (give, "GRANT SELECT ON {} TO {}"),
    ):
        for database, table, who in sorted(rights):
            target = f"{database}.{f'`{table}`' if table else '*'}"
            try:
                run(statement.format(target, f"`{who}`"))
            except (requests.RequestException, RuntimeError) as error:
                failed.append(f"{database}.{table or '*'}")
                print(f"{error}")
                continue
            _report([(database, table, who)], "reads" if rights is give else "no longer reads")
    stayed = take & _outsiders()
    _report(stayed, "still holds a right on")
    return failed + [f"{database}.{table or '*'}" for database, table, _ in sorted(stayed)]
