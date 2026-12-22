"""Test a product's gold tables against its contract, on the engine that built them.

    check_contract.py <contract> <engine> <gold schema> <result.json>

A contract is written the way people read the product: the types and the SQL of its rules
are Trino's. The test puts both in the words of the product's own engine, so a product needs
no other engine to run, and moving it to another engine leaves its contract as it is.

Where the test connects, and as a consequence who receives its credentials, is the
platform's to decide and not the contract's: the servers it names are not used.
"""

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import sqlglot
import yaml
from sqlglot import exp

# The language of the rules in a contract.
WRITTEN_IN = "trino"
PROFILES = Path(os.environ.get("DBT_PROFILES_DIR", "/opt/platform/dbt")) / "profiles.yml"
SERVER = "engine"


def translated_rule(query: str, engine: str) -> str:
    """The same query for this engine; one that cannot be said there is an error."""
    if engine == WRITTEN_IN:
        return query
    rule = sqlglot.parse_one(query, read=WRITTEN_IN)
    if engine == "spark":
        # Spark names a column after its expression, and not twice the same.
        for column in rule.selects:
            if not column.alias_or_name:
                column.replace(exp.alias_(column.copy(), "outcome"))
    return rule.sql(dialect=engine, unsupported_level=sqlglot.ErrorLevel.RAISE)


def translated_type(declared: str, engine: str) -> str:
    """What a column that people see with this type in Trino is on the engine itself."""
    if engine == WRITTEN_IN:
        return declared
    kind = exp.DataType.build(declared, dialect=WRITTEN_IN)
    if kind.this == exp.DataType.Type.VARCHAR and engine != "duckdb":
        return {"clickhouse": "String", "postgres": "text", "spark": "string"}[engine]
    if kind.this == exp.DataType.Type.TIMESTAMP:
        # How many digits of a second Trino shows is no part of the type everywhere.
        return "DateTime" if engine == "clickhouse" else "timestamp"
    if engine == "clickhouse":
        kind.set("nullable", False)
    return kind.sql(dialect=engine)


def for_engine(contract: dict[str, Any], engine: str, server: dict[str, Any]) -> dict[str, Any]:
    """The contract with this one server, and its rules and types as the engine has them."""

    def rules(of: dict[str, Any]) -> None:
        for rule in of.get("quality", []):
            if "query" in rule:
                rule["query"] = translated_rule(rule["query"], engine)

    contract["servers"] = [{"server": SERVER, **server}]
    for table in contract.get("schema", []):
        rules(table)
        for column in table.get("properties", []):
            rules(column)
            if "physicalType" in column:
                column["physicalType"] = translated_type(column["physicalType"], engine)
    return contract


def profile(engine: str) -> dict[str, Any]:
    """The engine's part of the dbt profile, filled in: a test connects as a build does."""
    from jinja2 import Environment

    def filled(value: object) -> object:
        if isinstance(value, dict):
            return {name: filled(one) for name, one in value.items()}
        if isinstance(value, list):
            return [filled(one) for one in value]
        return render(value) if isinstance(value, str) else value

    def render(text: str) -> str:
        return Environment(autoescape=False).from_string(text).render(env_var=env_var)

    def env_var(name: str, default: str | None = None) -> str:
        return os.environ[name] if default is None else os.environ.get(name, default)

    return filled(yaml.safe_load(PROFILES.read_text())["lakehouse"]["outputs"][engine])


def quoted(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def on_duckdb(schema: str) -> tuple[dict[str, Any], dict[str, Any]]:
    import duckdb
    import ibis
    from datacontract.engines.ibis import native_type
    from datacontract.engines.ibis.connections import connect

    # DuckDB 2 dropped two names that ibis still calls; they are the ones on the right.
    for gone, now in (
        ("fetch_arrow_table", duckdb.DuckDBPyConnection.to_arrow_table),
        ("fetch_record_batch", duckdb.DuckDBPyConnection.to_arrow_reader),
    ):
        if not hasattr(duckdb.DuckDBPyConnection, gone):
            setattr(duckdb.DuckDBPyConnection, gone, now)
    settings = profile("duckdb")
    connection = duckdb.connect(":memory:")
    for name in settings["extensions"]:
        connection.execute(f"LOAD {name}")
    for name, value in settings["settings"].items():
        connection.execute(f"SET {name} = {quoted(value)}")
    secret = next(one for one in settings["secrets"] if one["type"] == "iceberg")
    options = ", ".join(
        f"{name.upper()} {quoted(value)}" for name, value in secret.items() if name != "name"
    )
    connection.execute(f"CREATE SECRET {secret['name']} ({options})")
    lake = settings["attach"][0]
    options = ", ".join(
        f"{name.upper()} {quoted(value)}" for name, value in lake["options"].items()
    )
    connection.execute(
        f"ATTACH {quoted(lake['path'])} AS {lake['alias']} (TYPE {lake['type']}, {options})"
    )
    connection.execute(f"USE {lake['alias']}.{schema}")
    # The tool opens a DuckDB file by its path and has no way in for a connection that has
    # the lake attached, nor does it look up the types DuckDB has. The version is pinned.
    connect._connect_duckdb_database = lambda *_: ibis.duckdb.from_connection(connection)
    native_type._CATALOG_STRATEGY["duckdb"] = "attached"
    native_type._READERS["attached"] = lambda _con, _server, table: described(
        connection.execute(f'DESCRIBE "{table}"').fetchall()
    )
    return {"type": "duckdb", "database": ":memory:", "schema": schema}, {}


def on_spark(schema: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from datacontract.engines.ibis import native_type
    from pyspark.sql import SparkSession

    builder = SparkSession.builder.master("local[*]").appName("contract test")
    for name, value in profile("spark")["server_side_parameters"].items():
        builder = builder.config(name, value)
    session = builder.getOrCreate()
    session.sparkContext.setLogLevel("ERROR")
    session.sql(f"USE lake.{schema}")
    native_type._CATALOG_STRATEGY["dataframe"] = "session"
    native_type._READERS["session"] = lambda _con, _server, table: dict(session.table(table).dtypes)
    # The standard for contracts knows no session; this is how the tool wants it written.
    kind = {"property": "customType", "value": "dataframe"}
    return {"type": "custom", "customProperties": [kind]}, {"spark": session}


def on_trino(schema: str) -> tuple[dict[str, Any], dict[str, Any]]:
    import access_token

    os.environ["DATACONTRACT_TRINO_AUTHENTICATION"] = "jwt"
    os.environ["DATACONTRACT_TRINO_JWT_TOKEN"] = access_token.fetch()
    os.environ["REQUESTS_CA_BUNDLE"] = os.environ.get("TRINO_CA", "")
    return {
        "type": "trino",
        "host": os.environ["TRINO_HOST"],
        "port": int(os.environ["TRINO_PORT"]),
        "catalog": profile("trino")["database"],
        "schema": schema,
    }, {}


def on_postgres(schema: str) -> tuple[dict[str, Any], dict[str, Any]]:
    settings = profile("postgres")
    os.environ["DATACONTRACT_POSTGRES_USERNAME"] = settings["user"]
    os.environ["DATACONTRACT_POSTGRES_PASSWORD"] = settings["password"]
    return {
        "type": "postgres",
        "host": settings["host"],
        "port": settings["port"],
        "database": settings["dbname"],
        "schema": schema,
    }, {}


def on_clickhouse(schema: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from clickhouse_connect.driver.query import QueryResult

    # To run a rule ibis first makes a view of it, which this user may not. The tool then
    # sends the rule as it is, and looks for the answer the way a database driver gives it.
    QueryResult.fetchone = lambda self: self.result_rows[0] if self.result_rows else None
    settings = profile("clickhouse")
    os.environ["DATACONTRACT_CLICKHOUSE_USERNAME"] = settings["user"]
    os.environ["DATACONTRACT_CLICKHOUSE_PASSWORD"] = settings["password"]
    return {
        "type": "clickhouse",
        "host": settings["host"],
        "port": settings["port"],
        "database": schema,
    }, {}


def described(rows: list[tuple[Any, ...]]) -> dict[str, str]:
    return {row[0].lower(): str(row[1]) for row in rows}


# How to reach the gold tables on each engine: the server for the contract, and what the
# test tool gets besides it.
ENGINES: dict[str, Callable[[str], tuple[dict[str, Any], dict[str, Any]]]] = {
    "duckdb": on_duckdb,
    "trino": on_trino,
    "spark": on_spark,
    "postgres": on_postgres,
    "clickhouse": on_clickhouse,
}


def main() -> int:
    source, engine, schema, result = sys.argv[1:]
    from datacontract.data_contract import DataContract
    from datacontract.output.json_test_results import write_json_test_results

    server, options = ENGINES[engine](schema)
    contract = for_engine(yaml.safe_load(Path(source).read_text()), engine, server)
    run = DataContract(
        data_contract_str=yaml.safe_dump(contract, sort_keys=False), server=SERVER, **options
    ).test()
    write_json_test_results(run, Path(result))
    for check in run.checks:
        print(
            f"{check.result.value:<8} {check.name}" + (f": {check.reason}" if check.reason else "")
        )
    print(f"contract test on {engine}: {run.result.value}")
    # A check that could not be done is no check that passed.
    return 0 if run.result.value == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
