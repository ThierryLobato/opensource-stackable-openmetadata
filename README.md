# opensource-stackable-openmetadata

**Order a data product and choose the engine that builds it: DuckDB, Trino, Spark or
Postgres.** The choice is made per product, by the team that owns it. This is how:

<!-- engine-diagram:start -->
```mermaid
%%{init: {'flowchart': {'wrappingWidth': 420, 'nodeSpacing': 25, 'rankSpacing': 28}}}%%
flowchart TD
    limit1{{"Must the table stay readable during a full rebuild?"}}:::question
    limit1 -- "yes" --> limit1out["Rules out DuckDB and Trino"]:::out
    limit1out --> limit2
    limit1 -- "no" --> limit2
    limit2{{"Must new source fields arrive by themselves?"}}:::question
    limit2 -- "yes" --> limit2out["Rules out Trino"]:::out
    limit2out --> limit3
    limit2 -- "no" --> limit3
    limit3{{"Must the tables be in the lake?<br/>or: Does it read products in the lake?"}}:::question
    limit3 -- "yes" --> limit3out["Rules out Postgres"]:::out
    limit3out --> limit4
    limit3 -- "no" --> limit4
    limit4{{"Does it read products in the warehouse?"}}:::question
    limit4 -- "yes" --> limit4out["Rules out DuckDB, Trino and Spark"]:::out
    limit4out --> limit5
    limit4 -- "no" --> limit5
    limit5{{"Does it read a table of another domain that it may see only in part?"}}:::question
    limit5 -- "yes" --> limit5out["Rules out DuckDB, Spark and Postgres"]:::out
    limit5out --> strengths
    limit5 -- "no" --> strengths
    strengths{{"Of the engines left: which fits the product best?"}}:::question
    strengths -- "a tie, or none" --> team["<b>The team chooses</b>"]:::team
    strengths --> duckdb["<b>DuckDB</b><br/>the product<br/>runs every hour or more often<br/>is built and tested on a laptop"]:::duckdb
    strengths --> trino["<b>Trino</b><br/>the product<br/>joins large tables, or many<br/>must grow by adding machines"]:::trino
    strengths --> spark["<b>Spark</b><br/>the product<br/>reuses Spark code<br/>moves to a Spark cluster later"]:::spark
    strengths --> postgres["<b>Postgres</b><br/>the product<br/>is meant for a Postgres database<br/>comes from a team that works in Postgres"]:::postgres
    postgres ~~~ room["<br/><br/>"]:::room
    classDef room fill:none,stroke:none
    classDef question fill:#dbeafe,stroke:#1d4ed8,color:#0b1f4d
    classDef out fill:#fee2e2,stroke:#b91c1c,color:#4c0d0d
    classDef team fill:#f3f4f6,stroke:#4b5563,color:#111827
    classDef duckdb fill:#fef08a,stroke:#a16207,color:#3b2a04
    classDef trino fill:#fbcfe8,stroke:#be185d,color:#4a0a26
    classDef spark fill:#fed7aa,stroke:#c2410c,color:#431407
    classDef postgres fill:#bbf7d0,stroke:#15803d,color:#052e13
```
<!-- engine-diagram:end -->

Every question is asked, from the top, and a yes takes engines out. Of the engines that are
left, the one that fits the product best is the advice; the team decides. `uv run vend
engine` asks the same questions one by one, and [Which engine](#which-engine) has what
speaks for and against each engine and the limits in full.

## Why the engine is a choice

A product that runs every hour on a little data, one that joins large tables, one that
reuses Spark code and one that feeds an application on Postgres do not want the same engine.
A platform with one engine makes three of them pay for the fourth. A platform where every
team brings its own leaves each with its own access rules, tests and documentation.

Here the engine is one line in the product definition, `engine: duckdb`, `trino`, `spark` or
`postgres`, and everything around it is the same for all four:

- **They are equals.** None is the default and none is prescribed. Each reads the landing
  zone itself, builds bronze, silver and gold, reads other products and reads gold of
  another domain.
- **Consumers do not notice.** DuckDB, Trino and Spark write Iceberg tables to one catalog,
  Postgres keeps its tables in a warehouse, and people query all of them through Trino under
  one set of rules.
- **It stays visible.** In OpenMetadata every engine is a database service of its own, so a
  table shows both what built it and where it is stored.

## What the platform does with it

It is a data product vending machine. A team orders a product by opening a pull request with
a data contract and a product definition. The platform then ingests the source, builds the
layers on the engine that was chosen, tests the result against the contract, shows it in the
catalog and lets people see only what their groups allow. It is made with open source parts
only, for data platform engineers who want to see such a platform work end to end.

## Status

The vending machine works for products fed by a REST API, on each of the four
engines: `vend new` scaffolds a product and Airflow runs it end to end. There are two
domains, `sales` and `finance`, and ten products. Domains come from the identity provider
and are enforced in the catalog and the warehouse (per table), in Trino (per domain,
column and row) and in Airflow. OpenMetadata is the shell around it: tables,
lineage, pipelines, contracts and apps. It runs with Docker Compose, and on a local
Kubernetes cluster with [Stackable](docs/kubernetes.md). It is built for local
development, not hardened for production; [Access and secrets](docs/access.md) and
[SECURITY.md](SECURITY.md) say what does not hold yet. See [`spikes/phase0/`](spikes/phase0/)
for the proof of the architecture.

## Infrastructure

![The services people use, the services behind them, the stores and the four ways the platform runs](docs/infrastructure.drawio.png)

Every service the platform runs and where it keeps its data. The file opens in
[draw.io](https://www.drawio.com) for editing: the diagram is stored inside the image.
How data and identity move between the services is in [Architecture](docs/architecture.md).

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
- A build that fails leaves the table as it was, on every engine. DuckDB builds the new
  table aside under `<table>__dbt_tmp` and swaps it in when that has worked; nothing lists
  or shares a table of that name.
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

None of the four is the default and `product.yml` has to name one. What sets them apart is
what each is good at and where each stops, so that is what the choice goes by, in the two steps
[the tree at the top](#opensource-stackable-openmetadata) draws:

1. **Limits.** Each is a question about the product; a yes rules out the engines that cannot
   do it. What a product reads of other products is among them.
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
**For and against.** The same for every engine, side by side.

| Engine | For | Against |
|---|---|---|
| **DuckDB** | + The fastest start of the four: it runs inside the task, with no server or session to start.<br/>+ One library: the build that runs in the task runs on a laptop as it is. | - Runs inside the task, within the memory that task has.<br/>- Not a server OpenMetadata can read: the catalog reads its tables in the lake through Trino, so its database service there carries the type Trino.<br/>- Cannot replace a lake table in one step: it builds the new one aside and swaps it in, and for the moment of the swap the table is not there.<br/>- Not when readers must never miss the table while it is built anew in full.<br/>- Not when the product reads tables of other products that are kept in the warehouse.<br/>- Not when it reads another domain's table without the right to all its columns and rows. |
| **Trino** | + Built for large queries and joins over many tables.<br/>+ A server that grows by adding workers; here it has one node. | - Shares the one Trino node with the contract tests and with the people who query.<br/>- Not when readers must never miss the table while it is built anew in full.<br/>- Not when a new field of the source must arrive in bronze without a change to the product.<br/>- Not when the product reads tables of other products that are kept in the warehouse. |
| **Spark** | + Spark code a team already has runs as it is.<br/>+ The same models run on a Spark cluster; here Spark runs as a local session. | - Runs as a local session inside the task: slow to start and no cluster behind it.<br/>- Not a server OpenMetadata can read: the catalog reads its tables in the lake through Trino, so its database service there carries the type Trino.<br/>- Not when the product reads tables of other products that are kept in the warehouse.<br/>- Not when it reads another domain's table without the right to all its columns and rows. |
| **Postgres** | + The tables are in Postgres itself, under a role of the product's own domain.<br/>+ Known by most teams: the same SQL runs in their own Postgres. | - People read it through Trino; a product on a lake engine does not read it.<br/>- Shares a server with the platform's own databases here.<br/>- Not when the tables must be in the lake, as Iceberg.<br/>- Not when the product reads tables of other products that are kept in the lake.<br/>- Not when it reads another domain's table without the right to all its columns and rows. |

**The limits in one view.** A yes rules an engine out.

| Limit: a yes rules out | DuckDB | Trino | Spark | Postgres |
|---|---|---|---|---|
| Must readers never miss the table while it is built anew in full? | ruled out | ruled out |  |  |
| Must a new field of the source arrive in bronze without a change to the product? |  | ruled out |  |  |
| Must the tables be in the lake, as Iceberg? |  |  |  | ruled out |
| Does the product read tables of other products that are kept in the lake? |  |  |  | ruled out |
| Does the product read tables of other products that are kept in the warehouse? | ruled out | ruled out | ruled out |  |
| Does it read another domain's table without the right to all its columns and rows? | ruled out |  | ruled out | ruled out |

**What else differs.** Where the tables are kept, what an engine reads of another domain and how it loads incrementally.

| Engine | Stores as | Reads of another domain | Loads incrementally with |
|---|---|---|---|
| `duckdb` | Iceberg tables on Parquet files, in the lake | Tables in the lake, whole, so only where the reading domain holds the right to all its columns and rows | `delete+insert` on a unique key. |
| `trino` | Iceberg tables on Parquet files, in the lake | Tables in the lake, through the policy engine: masked per column and filtered per row, so also with a right to part of a table | `merge` on a unique key, with `views_enabled=false`: the catalog of the lake takes no view from Trino. |
| `spark` | Iceberg tables on Parquet files, in the lake | Tables in the lake, whole, so only where the reading domain holds the right to all its columns and rows | `merge` on a unique key. |
| `postgres` | Tables of Postgres itself, in the database `warehouse` | Tables in the warehouse, whole, so only where the reading domain holds the right to all its columns and rows | `merge` on a unique key. |

On every engine:

- The templates build every table anew on each run. A model loads incrementally when its own config says so: every engine can, adding and changing rows on a unique key, and the table then stays the same table.
- A table built anew is a new table on DuckDB, Trino and Postgres; Spark replaces it and keeps it. A pipeline of another domain that reads a new table directly gets it back in the next round of the access sync, up to two minutes later; its DAG retries for that.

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
The refs are read from the text of the models, so a ref is written as `ref('<model>')`,
one name between quotes; `vend validate` refuses another form, and a ref in a comment is
no read.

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
| [On OpenShift](docs/openshift.md) | The same platform on OpenShift: git-sync, Routes, the cluster's registry |
| [Haven and Haven+](docs/haven.md) | Where the platform stands against the Dutch standard for clusters, and following Haven+ through Argo CD |
| [Development](docs/development.md) | Linting, tests and how the repository is put together |
| [Decisions](docs/adr/README.md) | One record per choice that shapes the platform |

## License

Apache License 2.0, see [`LICENSE`](LICENSE).
