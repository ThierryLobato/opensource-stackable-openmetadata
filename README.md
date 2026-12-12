# opensource-dbt-engine

A data product vending machine: an open source data platform where a team orders a data product by opening a pull request.
The pull request contains a data contract and a product definition; the platform provides
ingestion, medallion layers, contract checks and metadata registration.

**Status:** the vending machine works for DuckDB products fed by a REST API: `vend new`
scaffolds a product and Airflow runs it end to end. Trino and Spark as product engines,
OpenMetadata and access control are not built yet. See [`spikes/phase0/`](spikes/phase0/) for the proof of the architecture.

## Quickstart

Requires Docker with Compose v2, `make` and `openssl`. Give Docker at least 4 GB of memory.

```bash
make up
```

```bash
make health
```

`make up` creates `.env` with generated secrets, builds the Airflow image and starts
everything. The first build downloads about 4 GB.

| Service | URL | Notes |
|---|---|---|
| Airflow | http://localhost:8080 | user and password are in `.env` |
| Trino | http://localhost:8081 | catalog `lake`, no authentication |
| Lakekeeper | http://localhost:8181 | Iceberg REST catalog |
| Object storage console | http://localhost:9001 | keys are in `.env` |

`make down` stops the stack and keeps the data; `make clean` also deletes the data.

## Ordering a data product

The `vend` CLI needs [uv](https://docs.astral.sh/uv/). Run it from `vending/`:

```bash
uv run vend new sales customers --root .. --base-url https://jaffle-shop.scalevector.ai/api/v1 --resource customers
```

That creates two things:

- `products/sales/customers/`: the data contract (`contract.odcs.yaml`, ODCS v3.1.0) and
  the product definition (`product.yml`: engine, schedule, source).
- `dbt/models/sales/customers/`: a bronze, silver and gold model per resource.

The domain and product name come from the directory path and are not repeated in the files.
The scaffold runs as it is; fill in the typed columns in silver and gold and describe them
in the contract.

```bash
make validate
```

checks every product: the definition, the contract, the naming rules and that each contract
table has a gold model. Open a pull request; once merged, Airflow shows a DAG named
`<domain>__<product>` with three tasks:

1. `ingest`: dlt writes Parquet to the landing zone.
2. `dbt_build`: dbt builds the Iceberg tables `lake.<domain>__{bronze,silver,gold}.<product>__*`
   and runs the tests.
3. `contract_test`: the gold tables are checked against the contract through Trino.

Two example products are included: `sales/orders` (typed models, full contract) and
`sales/customers` (the unmodified scaffold).

## Development

```bash
uvx pre-commit install
```

The hooks run ruff on Python and sqlfluff on the dbt models. SQL uses uppercase keywords
and lowercase identifiers. `make test` runs the unit tests of the CLI.

Measured when idle: about 1.9 GB of memory in total, of which Trino 0.9 GB and the three
Airflow processes 0.8 GB. The Airflow image is 4.3 GB because it carries dbt with three
adapters, DuckDB, Polars, PySpark, a JVM and the Iceberg jars.

The stack has no authentication between services and is meant for local development only.

## Architecture

```
contract.odcs.yaml + product.yml (PR) --> vend CLI --> dbt scaffold + validation
                                              |
                                              v
                              Airflow DAG factory (one DAG per product)

source --> Airflow + dlt --> landing zone (Parquet on object storage)
                                 |
                                 v   dbt, engine chosen per product:
                                 |   DuckDB | Trino | Spark  (+ Polars in Python models)
                   bronze --> silver --> gold     Iceberg tables, one REST catalog
                                 |
                                 v
                   contract check (datacontract test) through Trino
                                 |
                                 v
     OpenMetadata: catalog, contracts, lineage, ownership, tests, domains
```

| Concern | Component |
|---|---|
| Orchestration | Apache Airflow 3 |
| Ingestion | dlt |
| Table format and catalog | Apache Iceberg, Lakekeeper (REST catalog) |
| Transformation | dbt Core 1.x with dbt-duckdb, dbt-trino and dbt-spark |
| Engines | DuckDB (default), Trino, Spark, Polars (inside dbt Python models) |
| Data contracts | Open Data Contract Standard v3.1.0, datacontract-cli |
| Metadata | OpenMetadata, fed through its Trino connector |

## License

Apache License 2.0, see [`LICENSE`](LICENSE).
