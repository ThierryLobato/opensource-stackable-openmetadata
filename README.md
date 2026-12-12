# opensource-dbt-engine

A data product vending machine: an open source data platform where a team orders a data product by opening a pull request.
The pull request contains a data contract and a product definition; the platform provides
ingestion, medallion layers, contract checks and metadata registration.

**Status:** the vending machine works for products fed by a REST API, on DuckDB, Trino or
Spark, with Polars for Python models: `vend new` scaffolds a product and Airflow runs it end
to end, and OpenMetadata can be switched on as a catalog around it. Access control is not
built yet: least privilege is a requirement of this project and the core stack does not meet
it so far. See [`spikes/phase0/`](spikes/phase0/) for the proof of the architecture.

## Quickstart

Requires Docker with Compose v2 and [uv](https://docs.astral.sh/uv/). Give Docker at least
6 GB of memory. The commands are the same on macOS, Linux and Windows; only uv manages
Python packages, for the tooling here and inside the Airflow image.

```bash
uv sync
```

```bash
uv run poe up
```

```bash
uv run poe health
```

`poe up` creates `.env` with generated secrets, builds the Airflow image and starts
everything. The first build downloads about 4 GB. `uv run poe` lists every task.

| Service | URL | Notes |
|---|---|---|
| Airflow | http://localhost:8080 | user and password are in `.env` |
| Trino | http://localhost:8081 | catalog `lake`, no authentication |
| Lakekeeper | http://localhost:8181 | Iceberg REST catalog |
| Object storage console | http://localhost:9001 | user `root`, password `S3_ROOT_PASSWORD` in `.env` |

`uv run poe down` stops the stack and keeps the data; `uv run poe clean` also deletes the data.

On Windows, clone with the line endings the repository asks for (`.gitattributes` forces LF);
scripts that run inside the Linux containers break on CRLF.

## Ordering a data product

```bash
uv run vend new sales customers --base-url https://jaffle-shop.scalevector.ai/api/v1 --resource customers
```

That creates two things:

- `products/sales/customers/`: the data contract (`contract.odcs.yaml`, ODCS v3.1.0) and
  the product definition (`product.yml`: engine, schedule, source).
- `dbt/models/sales/customers/`: a bronze, silver and gold model per resource.

Options: `--engine trino|spark` builds silver and gold on that engine, `--polars` makes gold
a Polars Python model, `--key` names the identifying column and `--param key=value` adds a
query parameter for the source API.

The domain and product name come from the directory path and are not repeated in the files.
Models live under `dbt/models/<domain>/<product>/<layer>/`; there is no folder per engine,
because the engine is a property of the product. The scaffold runs as it is; fill in the
typed columns in silver and gold and describe them in the contract.

```bash
uv run poe validate
```

checks every product: the definition, the contract, the naming rules and that each contract
table has a gold model. Open a pull request; once merged, Airflow shows a DAG named
`<domain>__<product>` with four tasks:

1. `ingest`: dlt writes Parquet to the landing zone.
2. `dbt_bronze`: DuckDB loads the landing zone into `lake.<domain>__bronze`, for every product.
3. `dbt_build`: the product's engine builds `lake.<domain>__silver` and `lake.<domain>__gold`
   and runs the tests.
4. `contract_test`: the gold tables are checked against the contract through Trino.

### Choosing an engine

All engines write Iceberg tables to the same catalog, so a product can read any other
product's tables regardless of what built them.

| Engine | Use it when | Limits here |
|---|---|---|
| `duckdb` (default) | The data fits on one machine. Fastest start, no cluster. | Every run rebuilds the table: drop, then create, so readers can briefly miss it. No incremental models. |
| `duckdb` with `--polars` | The logic is easier in DataFrame code than in SQL. | Same as DuckDB. The model loads its inputs into memory. Column checks happen only in the contract test. |
| `trino` | Queries are large or join many products; you want the engine consumers also query with. | No Python models. Shares the one Trino node with the contract tests. |
| `spark` | You need Spark SQL or already have Spark logic. | Runs as a local session inside the Airflow worker: slow to start and no cluster behind it. |

SQL differs per engine. The scaffold writes Trino and Spark models in SQL both accept and
marks each file with its lint dialect (`-- sqlfluff:dialect:trino`).

### Example products

| Product | Engine | Shows |
|---|---|---|
| `sales/orders` | duckdb | typed models and a full contract |
| `sales/customers` | duckdb | the unmodified scaffold |
| `sales/stores` | trino | silver and gold built by Trino |
| `sales/menu` | spark | silver and gold built by Spark |
| `sales/order_items` | duckdb + polars | a Polars model that joins its own data to the Spark-built menu |

### Order between products

A product that reads another product's tables with `ref()` runs after it. Nothing is
declared: the order follows from the refs in the dbt models, and `uv run vend list` shows it.

- The last task of every DAG marks the product as updated, only when its contract test passed.
- A product that reads other products has no `schedule`. It starts when all products it
  reads have been updated since its previous run; `vend validate` rejects a schedule on it.
- `vend validate` also rejects products that read each other in a circle, refs to models
  that belong to no product, and two products with the same name.

`sales/order_items` reads `sales/menu`, so a run of `sales__menu` starts `sales__order_items`.

## The catalog: OpenMetadata

Optional. It needs about 2.5 GB of extra memory, so give Docker 8 GB. Add this line to `.env` and start again:

```
COMPOSE_PROFILES=catalog
```

```bash
uv run poe up
```

OpenMetadata is then at http://localhost:8585. Sign in as `admin@open-metadata.org` with
`OPENMETADATA_ADMIN_PASSWORD` from `.env`; the first start replaces OpenMetadata's
well-known default password with that generated one.

After every product run that passed its contract test, the DAG `catalog_sync` brings
OpenMetadata up to date. Unpause it once in Airflow. For each product it sets:

- the tables of all three layers, read through Trino;
- descriptions, test results and lineage from the dbt artifacts, across engines and products;
- a team as owner, the domain and a data product with the gold tables as output ports;
- the data contract, imported from `contract.odcs.yaml`.

Airflow only holds the token of a bot, `platform-sync`, that may maintain the entities the
sync writes and nothing else: it cannot touch users, roles or policies. The token is valid
for 30 days and renewed on every start.

Not there yet: DAGs as pipelines in the lineage, tags from the contract, and owners taken
from an identity provider instead of from the contract.

## Development

```bash
uv run poe setup
```

installs the git hooks. They run ruff on Python and sqlfluff on the dbt models, with tool
versions taken from `uv.lock`. SQL uses uppercase keywords and lowercase identifiers.
`uv run poe test` runs the unit tests of the CLI and `uv run poe lint` runs every hook.

There are three lockfiles: `uv.lock` for the tooling in this repository and
`platform/airflow/uv.lock` for what the Airflow tasks run, plus
`platform/airflow/catalog/uv.lock` for the OpenMetadata ingestion. After changing a
`pyproject.toml`, run `uv run poe lock`.

Measured when idle: about 1.9 GB of memory in total, of which Trino 0.9 GB and the three
Airflow processes 0.8 GB. With five products running at once the scheduler and Trino each
used about 1.3 GB. The Airflow image is 4.7 GB because it carries dbt with three
adapters, DuckDB, Polars, PySpark, a JVM and the Iceberg jars.

## Access and secrets

Least privilege is a requirement of this project. What holds today, and is checked by
`uv run poe health`:

- Airflow, Lakekeeper and OpenMetadata each have their own database role, without admin
  rights, that reaches only its own database.
- Object storage has one identity per job: `lakekeeper` for the lake bucket, `ingestion`
  to write the landing bucket and `landing-reader` to read it.
- The storage keys are encrypted Airflow connections, handed to the one task that needs
  them: ingestion gets the write key, bronze the read key, silver, gold and the contract
  test get none. The Airflow services and Trino hold no secret that belongs to another service.
- The Postgres superuser and the storage root key are used by the init containers only.

What does not hold yet: Lakekeeper and Trino have no authentication, and every product DAG
runs with the same identity, so a DAG of one domain can write to another domain's tables.
Use this stack for local development only.

After pulling a version that changes roles or identities, `uv run poe up` may ask you to
run `uv run poe clean`, which deletes the local data.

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
