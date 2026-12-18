# opensource-stackable-openmetadata

A data product vending machine: an open source data platform where a team orders a data product by opening a pull request.
The pull request contains a data contract and a product definition; the platform provides
ingestion, medallion layers, contract checks and metadata registration.

**Every product chooses its own engine.** One line in the product definition, `engine:
duckdb`, `trino`, `spark` or `postgres`, decides what builds its bronze, silver and gold
tables. The four are equals: none is the default and none is prescribed. Each reads the
landing zone itself, builds all three layers, reads other products and reads gold of
another domain. The choice stays with the team that owns the product and costs nothing
downstream: DuckDB, Trino and Spark write Iceberg tables to the same catalog, Postgres
keeps its tables in a warehouse, and consumers query all of them through Trino under one
set of rules. In OpenMetadata every engine is a database service of its own, so a table
shows both what built it and where it is stored.

**Status:** the vending machine works for products fed by a REST API, on each of those
engines: `vend new` scaffolds a product and Airflow runs it end to end. There are two
domains, `sales` and `finance`, and ten products. Domains come from the identity provider
and are enforced in the catalog and the warehouse (per table), in Trino (per domain,
column and row) and in Airflow. OpenMetadata is the shell around it: tables,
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
| Trino | https://localhost:8081 | catalogs `lake` and `warehouse`; needs a token, see [Access and secrets](docs/access.md) |
| OpenMetadata | http://localhost:8585 | optional; start it as [The catalog](docs/catalog.md) says, log in through Keycloak |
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
An app under `apps/` may read only products whose contract is `active`. Open a pull
request; once merged, Airflow shows a DAG named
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
- A product reads another product only through a table of that product's contract. That
  holds across domains too, on every engine; see
  [what an engine reads of another domain](#which-engine).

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
    iceberg --> catalog["OpenMetadata<br/>a database service per engine"]
    warehouse --> catalog
```

What stays the same whatever a product picks: the contract and its test, the domain's
identity and rights, the schemas `<domain>__bronze`, `__silver` and `__gold`, the order
between products, and how the product shows up in OpenMetadata. There each engine is a
database service (`duckdb`, `trino`, `spark`, `postgres`) holding the tables it builds,
and under it a database that says where they are stored (`lake` or `warehouse`). A table
and its pipeline also carry the tag of their engine. What changes is one line and the SQL
dialect of the models. `sales/order_items` shows it end to end: a model on DuckDB that
joins its own data to a table Spark built, read by consumers through Trino.

#### Which engine

The four engines are equals: none is the default, none is prescribed, and `product.yml`
has to name one. What sets them apart is what each is good at and where each stops, so that
is what the choice goes by, in two steps:

1. **Limits.** Each is a question about the product; a yes rules out the engines that cannot
   do it. What a product reads of another domain is among them.
2. **Strengths.** Every engine has two, each a question again. Of the engines that are
   left, the one with the most answers of yes is the advice.

```bash
uv run vend engine
```

`uv run vend engine --compare` shows the four side by side without asking anything.
`vend new` asks the same questions when it gets no `--engine`, and writes the answers into
`product.yml` as `engine_choice`, so it stays readable why a product is on its engine.
Without a terminal, give the answers that are yes: `--answer in_postgres=yes`.

The tree advises and the team decides. Where two engines fit equally, or nothing holds,
there is no advice and `vend new` wants an `--engine`: it never picks one by itself.
`--engine` together with answers records both, and where a product is on an engine its
answers rule out or do not call for, `vend validate` says so in a note and does not fail.

<!-- engine-tree:start -->
```mermaid
flowchart LR
    limits["First the limits:<br/>a yes rules an engine out"]
    count["Then the strengths:<br/>of the engines left,<br/>the one with the most wins"]
    limits --> count
    limits --> beyond_one_machine["Is the data more than one<br/>machine can hold?"]
    beyond_one_machine -. rules out .-> duckdb
    beyond_one_machine -. rules out .-> spark
    beyond_one_machine -. rules out .-> postgres
    limits --> always_readable["Must readers never miss the<br/>table while it is rebuilt?"]
    always_readable -. rules out .-> duckdb
    limits --> fields_by_themselves["Must a new field of the source<br/>arrive in bronze without a<br/>change to the product?"]
    fields_by_themselves -. rules out .-> trino
    limits --> in_the_lake["Must the tables be in the<br/>lake, as Iceberg?"]
    in_the_lake -. rules out .-> postgres
    limits --> other_domain_lake["Does the product read tables<br/>another domain keeps in the<br/>lake?"]
    other_domain_lake -. rules out .-> postgres
    limits --> other_domain_warehouse["Does the product read tables<br/>another domain keeps in the<br/>warehouse?"]
    other_domain_warehouse -. rules out .-> duckdb
    other_domain_warehouse -. rules out .-> trino
    other_domain_warehouse -. rules out .-> spark
    limits --> other_domain_partly["Does it read another domain's<br/>table without the right to all<br/>its columns and rows?"]
    other_domain_partly -. rules out .-> duckdb
    other_domain_partly -. rules out .-> spark
    other_domain_partly -. rules out .-> postgres
    count --> no_server["Should the product build<br/>without waiting on a shared<br/>server?"]
    no_server -- yes --> duckdb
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

| Engine | Stores as | Choose it when | Not when | Reads of another domain |
|---|---|---|---|---|
| `duckdb` | Iceberg tables on Parquet files, in the lake | Should the product build without waiting on a shared server?<br/>Does the product run often, so that seconds of start-up count? | The data is more than one machine can hold.<br/>Readers must never miss the table while it is rebuilt.<br/>The product reads tables another domain keeps in the warehouse.<br/>It reads another domain's table without the right to all its columns and rows. | Tables in the lake, whole, so only where the reading domain holds the right to all its columns and rows |
| `trino` | Iceberg tables on Parquet files, in the lake | Does the product join large tables or many products?<br/>Should consumers be able to run the product's SQL as it is? | A new field of the source must arrive in bronze without a change to the product.<br/>The product reads tables another domain keeps in the warehouse. | Tables in the lake, through the policy engine: masked per column and filtered per row, so also with a right to part of a table |
| `spark` | Iceberg tables on Parquet files, in the lake | Is there Spark logic the product should reuse?<br/>Does the product need Spark SQL, or does the team work in Spark? | The data is more than one machine can hold.<br/>The product reads tables another domain keeps in the warehouse.<br/>It reads another domain's table without the right to all its columns and rows. | Tables in the lake, whole, so only where the reading domain holds the right to all its columns and rows |
| `postgres` | Tables of Postgres itself, in the database `warehouse` | Must the tables of the product be in a Postgres database?<br/>Do the team or its tools work in Postgres? | The data is more than one machine can hold.<br/>The tables must be in the lake, as Iceberg.<br/>The product reads tables another domain keeps in the lake.<br/>It reads another domain's table without the right to all its columns and rows. | Tables in the warehouse, whole, so only where the reading domain holds the right to all its columns and rows |

For every product on it:

- **DuckDB**: Every run rebuilds the table in full; there are no incremental models.
- **Trino**: Shares the one Trino node with the contract tests and with the people who query.
- **Spark**: Runs as a local session inside the Airflow worker: slow to start and no cluster behind it.
- **Postgres**: Reads only its own landing data; products on other engines read it through Trino. Shares a server with the platform's own databases here.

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

Every engine reads gold of another domain itself, with `ref()`, where that table is in
its own store. How differs. Trino reads through the policy engine, masked per column and
filtered per row. DuckDB, Spark and Postgres read a table straight from where it is stored,
so they get it whole; the [access sync](docs/access.md) therefore gives a domain's pipeline
one table at a time, and only a table of which it may see every column and every row
according to the identity provider. Within a domain there is no difference.

### Example products

| Product | Engine | Shows |
|---|---|---|
| `sales/orders` | duckdb | a fact table with a row filter, and revenue per day defined once, in gold |
| `sales/customers` | duckdb | a dimension with a confidential column |
| `sales/stores` | trino | a dimension, silver and gold built by Trino |
| `sales/menu` | spark | a dimension, silver and gold built by Spark |
| `sales/order_items` | duckdb | a fact that joins its own lines to the orders and to the Spark-built menu |
| `sales/supplies` | postgres | a dimension in the warehouse, with a confidential column |
| `finance/prices_duckdb`, `prices_trino`, `prices_spark` | one each | the same product on three engines; each reads the menu of `sales` from the lake |
| `finance/prices_postgres` | postgres | reads the supplies of `sales` from the warehouse |

The contracts of `sales` are `active`; those of `finance` are drafts. A new product starts
as `draft`; before its status moves on, `vend validate` wants the contract to say what a consumer needs: purpose, limitations,
the grain of each table, a support channel and one example query.

### Order between products

A product that reads another product's tables with `ref()` runs after it. Nothing is
declared: the order follows from the refs in the dbt models, and `uv run vend list` shows it.

- The last task of every DAG marks the product as updated, only when its contract test passed.
- A product that reads other products has no `schedule`. It starts when all products it
  reads have been updated since its previous run; `vend validate` rejects a schedule on it.
- `vend validate` also rejects products that read each other in a circle, refs to models
  that belong to no product, and two products with the same name.

`sales/order_items` reads `sales/menu`, so a run of `sales__menu` starts
`sales__order_items`. The same holds across domains: the three `finance` products in the
lake start after `sales__menu`, and `finance__prices_postgres` after `sales__supplies`.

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
