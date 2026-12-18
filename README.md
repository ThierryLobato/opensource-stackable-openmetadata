# opensource-stackable-openmetadata

A data product vending machine: an open source data platform where a team orders a data product by opening a pull request.
The pull request contains a data contract and a product definition; the platform provides
ingestion, medallion layers, contract checks and metadata registration.

**Every product chooses its own engine.** One line in the product definition, `engine:
duckdb`, `trino`, `spark` or `postgres`, decides what builds its bronze, silver and gold
tables. The four are equals: each reads
the landing zone itself and builds all three layers. The choice stays with the team that
owns the product and costs nothing downstream: DuckDB, Trino and Spark write Iceberg tables
to the same catalog, Postgres keeps its tables in a warehouse, and consumers query all of
them through Trino under one set of rules. The catalog shows them the same way, whatever
built them.

**Status:** the vending machine works for products fed by a REST API, on each of those
engines: `vend new` scaffolds a product and Airflow runs it end to end. Domains come from the identity provider and are enforced in the catalog, in Trino
(per domain, column and row) and in Airflow. OpenMetadata is the shell around it: tables,
lineage, pipelines, contracts and apps. It runs with Docker Compose, and on a local
Kubernetes cluster with [Stackable](docs/kubernetes.md). It is built for local
development, not hardened for production; [Access and secrets](docs/access.md) and
[SECURITY.md](SECURITY.md) say what does not hold yet. See [`spikes/phase0/`](spikes/phase0/)
for the proof of the architecture.

## Quickstart

Requires Docker with Compose v2 and [uv](https://docs.astral.sh/uv/). Give Docker at least
8 GB of memory. The commands are the same on macOS, Linux and Windows; only uv manages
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
| Airflow | http://localhost:8080 | log in through Keycloak, see [Access and secrets](docs/access.md) |
| Sales overview | http://localhost:8501 | a Streamlit app on gold tables; log in through Keycloak, see [Apps](docs/access.md#apps) |
| Superset | http://localhost:8088 | optional; dashboards on the metrics the products define, see [Dashboards: Superset](docs/access.md#dashboards-superset) |
| Trino | https://localhost:8081 | catalog `lake`; needs a token, see [Access and secrets](docs/access.md) |
| Keycloak | http://localhost:8082 | `admin` / `KEYCLOAK_ADMIN_PASSWORD` in `.env` |
| Lakekeeper | http://localhost:8181 | Iceberg REST catalog |
| Object storage console | http://localhost:9001 | user `root`, password `S3_ROOT_PASSWORD` in `.env` |

`uv run poe down` stops the stack and keeps the data; `uv run poe clean` also deletes the data.

`.env` and the data belong together: the databases and the realm are created with the
secrets in it. If `.env` is lost or made anew while the data is kept, nothing can log in
to anything; run `uv run poe clean` and start again.

On Windows, clone with the line endings the repository asks for (`.gitattributes` forces LF);
scripts that run inside the Linux containers break on CRLF.

## Ordering a data product

```bash
uv run vend new sales customers --base-url https://jaffle-shop.scalevector.ai/api/v1 --resource customers
```

That asks a few questions to settle the engine (see [Which engine](#which-engine)) and
creates two things:

- `products/sales/customers/`: the data contract (`contract.odcs.yaml`, ODCS v3.1.0), the
  product definition (`product.yml`: engine, schedule, source) and the semantic model
  (`semantic.ossie.yaml`: [what the tables mean](docs/semantic-model.md)).
- `dbt/models/sales/customers/`: a bronze, silver and gold model per resource.

Options: `--engine duckdb|trino|spark|postgres` names the engine and skips the questions,
`--key` names the identifying column (`--key products=sku` for one
resource), `--kind dim` names the gold table `<product>__dim_<resource>` instead of
`<product>__fct_<resource>` (a fact is something that happened, a dimension is what it
happened to) and `--param key=value` adds a query parameter for the source API.

The domain and product name come from the directory path and are not repeated in the files.
Models live under `dbt/models/<domain>/<product>/<layer>/`; there is no folder per engine,
because the engine is a property of the product. The scaffold runs as it is; fill in the
typed columns in silver and gold and describe them in the contract.

```bash
uv run poe validate
```

checks every product: the definition, the contract, the naming rules and that each contract
table has a gold model. It also holds a product to what its contract says: every column the
contract calls required or unique has that dbt test on the gold model, and once the
contract's status is past `draft` the gold model names its columns instead of selecting `*`.
An app under `apps/` may read only products whose contract is `active`. Open a pull request; once merged, Airflow shows a DAG named
`<domain>__<product>` with four tasks:

1. `ingest`: dlt writes Parquet to the landing zone.
2. `dbt_bronze`: the product's engine loads the landing zone into `<domain>__bronze`.
3. `dbt_build`: the same engine builds `<domain>__silver` and `<domain>__gold` and runs the
   tests. The schemas are in the catalog `lake`, or in `warehouse` for a product on Postgres.
4. `contract_test`: the gold tables are checked against the contract through Trino.

How the data moves, the same for every product:

- The landing zone keeps every load. Bronze reads all of it, matching columns by name, so a
  field the source adds or drops does not break the load.
- Silver is the latest load only: a record that is gone at the source is gone from silver
  and gold after the next run. Ingestion fails when the source answers with no rows, so an
  empty answer does not empty the product.
- Every gold table has `_loaded_at`, the moment its load started, and the scaffolded
  contract has a rule that the newest load is less than two days old.
- All four engines work in UTC.
- Gold is replaced before the contract test runs, so for the length of that task consumers
  can read a table that then fails its contract. What the contract calls required or unique
  already fails the build one step earlier.
- A product reads another product only through a table of that product's contract, and
  another domain only when it runs on Trino, where that domain's masks and row filters apply.

### Choose your engine

The engine is a property of the product, not of the platform:

```yaml
# products/sales/menu/product.yml
engine: spark
```

```mermaid
flowchart LR
    yml["product.yml<br/>engine: ..."]
    subgraph engines["dbt builds bronze, silver and gold on the product's engine"]
        duckdb["DuckDB"]
        trino["Trino"]
        spark["Spark"]
        postgres["Postgres"]
    end
    yml --> engines
    iceberg[("lake<br/>one Iceberg catalog, Lakekeeper")]
    warehouse[("warehouse<br/>Postgres")]
    duckdb --> iceberg
    trino --> iceberg
    spark --> iceberg
    postgres --> warehouse
    iceberg --> other["other products<br/>ref() across engines"]
    iceberg --> people["consumers<br/>through Trino"]
    warehouse --> people
    iceberg --> catalog["OpenMetadata<br/>each table tagged with its engine"]
    warehouse --> catalog
```

What stays the same whatever a product picks: the contract and its test, the domain's
identity and rights, the schemas `<domain>__bronze`, `__silver` and `__gold`, the order
between products, and how the product shows up in OpenMetadata: each table carries a tag
with the engine that built it, each task of its pipeline names that engine, and the
service a table is under says where it is stored (`lake` or `warehouse`), not what read it. What changes is one line and the SQL dialect of the
models. `sales/order_items` shows it end to end: a model on DuckDB that joins its own data to a
table Spark built, read by consumers through Trino.

#### Which engine

The four engines are equals: none is the default, and `product.yml` has to name one. What
sets them apart is what each is good at, so that is what the choice goes by. Every engine
has two strengths, each put as a question about the product, and the engine with the most
answers of yes is the advice. `vend` asks the questions and shows the count per engine:

```bash
uv run vend engine
```

`uv run vend engine --compare` shows the four side by side without asking anything.
`vend new` asks the same questions when it gets no `--engine`, and writes the answers into
`product.yml` as `engine_choice`, so it stays readable why a product is on its engine.
Without a terminal, give the answers that are yes: `--answer in_postgres=yes`.

The count advises and the team decides. Where two engines fit equally, or no statement
holds, there is no advice and `vend new` wants an `--engine`: it never picks one by itself.
`--engine` together with answers records both, and where a product's engine differs from
what its answers call for, `vend validate` says so in a note and does not fail. One
question is not weighed: a product that reads another domain's gold runs on Trino, by rule.

<!-- engine-tree:start -->
```mermaid
flowchart LR
    rule{"Does the product read gold<br/>tables of another domain?"}
    count["Which of these hold for the product?<br/>The engine with the most wins"]
    rule -- yes, by rule --> trino
    rule -- no --> count
    count --> one_machine["Does the data of the product<br/>fit on one machine?"]
    one_machine -- yes --> duckdb
    count --> runs_often["Does the product run often, so<br/>that seconds of start-up<br/>count?"]
    runs_often -- yes --> duckdb
    count --> large_joins["Does the product join large<br/>tables or many products?"]
    large_joins -- yes --> trino
    count --> consumers_sql["Should consumers be able to<br/>run the product's SQL as it<br/>is?"]
    consumers_sql -- yes --> trino
    count --> spark_logic["Is there Spark logic the<br/>product should reuse?"]
    spark_logic -- yes --> spark
    count --> spark_sql["Does the product need Spark<br/>SQL, or does the team work in<br/>Spark?"]
    spark_sql -- yes --> spark
    count --> in_postgres["Must the tables of the product<br/>be in a Postgres database?"]
    in_postgres -- yes --> postgres
    count --> postgres_tools["Do the team or its tools work<br/>in Postgres?"]
    postgres_tools -- yes --> postgres
    duckdb(["DuckDB"])
    trino(["Trino"])
    spark(["Spark"])
    postgres(["Postgres"])
```

| Engine | Stores as | Choose it when | It then brings | Limits here |
|---|---|---|---|---|
| `duckdb` | Iceberg tables on Parquet files, in the lake | Does the data of the product fit on one machine?<br/>Does the product run often, so that seconds of start-up count? | Runs inside the task itself: no cluster to wait for or to share.<br/>The fastest start of the four. | The data has to fit on one machine.<br/>Every run rebuilds the table: drop, then create. Readers can briefly miss it, and a build that fails after the drop leaves no table until the next run that succeeds. No incremental models. |
| `trino` | Iceberg tables on Parquet files, in the lake | Does the product join large tables or many products?<br/>Should consumers be able to run the product's SQL as it is?<br/>Does the product read gold tables of another domain? | Built for large queries and joins over many tables.<br/>The engine consumers query with: what the product builds is what they run.<br/>The only engine that reads another domain's data through the policy engine, masked and filtered. | Shares the one Trino node with the contract tests.<br/>A new source field arrives in bronze only after `sources.yml` names it. |
| `spark` | Iceberg tables on Parquet files, in the lake | Is there Spark logic the product should reuse?<br/>Does the product need Spark SQL, or does the team work in Spark? | Spark logic a team already has runs as it is.<br/>Spark SQL with its functions, for a team that knows them. | Runs as a local session inside the Airflow worker: slow to start and no cluster behind it. |
| `postgres` | Tables of Postgres itself, in the database `warehouse` | Must the tables of the product be in a Postgres database?<br/>Do the team or its tools work in Postgres? | The tables are in Postgres itself, under a role of the product's own domain.<br/>Known by most teams, and their tools connect to it directly. | Not in the lake: the tables are in the database `warehouse`.<br/>Reads only its own landing data; other products read it through Trino.<br/>Shares a server with the platform's own databases here. |

Delta Lake is not offered: the catalog of the lake speaks Iceberg only, and of the four engines only Spark and Trino write Delta in full. Both formats keep the data in Parquet.
<!-- engine-tree:end -->

Every engine reads the landing zone in its own way, which is the one place where they are
not alike:

| Engine | Reads landing | With whose key | New source field |
|---|---|---|---|
| `duckdb` | `read_parquet` over the folder | The domain's temporary read key | Arrives by itself |
| `spark` | `parquet.<folder>` over s3a | The domain's temporary read key | Arrives by itself |
| `postgres` | `landing.load()`, which copies the files into `<domain>__landing` with pg_parquet | The warehouse's own key; the function takes the domain from the role that logged in | Arrives by itself |
| `trino` | A table in the catalog `landing`, declared from `sources.yml` on every run | Trino's own key; the policy engine allows a domain only its own folder | After `sources.yml` names it |

SQL differs per engine. The scaffold writes bronze for the engine chosen, and silver and
gold for Trino, Spark and Postgres in SQL all three accept, each file marked with its lint
dialect (`-- sqlfluff:dialect:trino`). The choices behind this are in
[docs/adr](docs/adr/README.md).

One thing does depend on the engine. A product on Trino reads another domain's gold
through the policy engine, so it gets that table masked and filtered; a product on DuckDB
or Spark would read through the catalog and get it whole. `vend validate` therefore lets
only a product on Trino read another domain. Within a domain there is no difference.

### Example products

| Product | Engine | Shows |
|---|---|---|
| `sales/orders` | duckdb | a fact table with a row filter, and revenue per day defined once, in gold |
| `sales/customers` | duckdb | a dimension with a confidential column |
| `sales/stores` | trino | a dimension, silver and gold built by Trino |
| `sales/menu` | spark | a dimension, silver and gold built by Spark |
| `sales/order_items` | duckdb | a fact that joins its own lines to the orders and to the Spark-built menu |

All five contracts are `active`. A new product starts as `draft`; before its status moves
on, `vend validate` wants the contract to say what a consumer needs: purpose, limitations,
the grain of each table, a support channel and one example query.

### Order between products

A product that reads another product's tables with `ref()` runs after it. Nothing is
declared: the order follows from the refs in the dbt models, and `uv run vend list` shows it.

- The last task of every DAG marks the product as updated, only when its contract test passed.
- A product that reads other products has no `schedule`. It starts when all products it
  reads have been updated since its previous run; `vend validate` rejects a schedule on it.
- `vend validate` also rejects products that read each other in a circle, refs to models
  that belong to no product, and two products with the same name.

`sales/order_items` reads `sales/menu`, so a run of `sales__menu` starts `sales__order_items`.

## Documentation

| Page | What it covers |
|---|---|
| [The semantic model](docs/semantic-model.md) | What the tables of a product mean: metrics, dimensions and joins, beside the contract |
| [The catalog](docs/catalog.md) | What OpenMetadata shows of a product and how it gets there |
| [Access and secrets](docs/access.md) | Domains, classified columns, row filters, apps, dashboards and querying as a person |
| [Architecture](docs/architecture.md) | The services and how data and identity move between them |
| [On Kubernetes](docs/kubernetes.md) | The same platform on a local kind or k3d cluster with the Stackable operators |
| [Development](docs/development.md) | Linting, tests and how the repository is put together |
| [Decisions](docs/adr/README.md) | One record per choice that shapes the platform |

## License

Apache License 2.0, see [`LICENSE`](LICENSE).
