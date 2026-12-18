# opensource-stackable-openmetadata

A data product vending machine: an open source data platform where a team orders a data product by opening a pull request.
The pull request contains a data contract and a product definition; the platform provides
ingestion, medallion layers, contract checks and metadata registration.

**Every product chooses its own engine.** One line in the product definition, `engine:
duckdb`, `trino`, `spark` or `postgres`, decides what builds its bronze, silver and gold
tables, with Polars for models that are easier in Python. The four are equals: each reads
the landing zone itself and builds all three layers. The choice stays with the team that
owns the product and costs nothing downstream: DuckDB, Trino and Spark write Iceberg tables
to the same catalog, Postgres keeps its tables in a warehouse, and consumers query all of
them through Trino under one set of rules. The catalog shows them the same way, whatever
built them.

**Status:** the vending machine works for products fed by a REST API, on each of those
engines: `vend new` scaffolds a product and Airflow runs it end to end. Domains come from the identity provider and are enforced in the catalog, in Trino
(per domain, column and row) and in Airflow. OpenMetadata is the shell around it: tables,
lineage, pipelines, contracts and apps. It runs with Docker Compose, and on a local
Kubernetes cluster with [Stackable](#on-kubernetes-with-stackable). It is built for local
development, not hardened for production; [Access and secrets](#access-and-secrets) and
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
| Airflow | http://localhost:8080 | log in through Keycloak, see [Access and secrets](#access-and-secrets) |
| Sales overview | http://localhost:8501 | a Streamlit app on gold tables; log in through Keycloak, see [Apps](#apps) |
| Superset | http://localhost:8088 | optional; dashboards on the metrics the products define, see [Dashboards: Superset](#dashboards-superset) |
| Trino | https://localhost:8081 | catalog `lake`; needs a token, see [Access and secrets](#access-and-secrets) |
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

That creates two things:

- `products/sales/customers/`: the data contract (`contract.odcs.yaml`, ODCS v3.1.0), the
  product definition (`product.yml`: engine, schedule, source) and the semantic model
  (`semantic.ossie.yaml`: what the tables mean).
- `dbt/models/sales/customers/`: a bronze, silver and gold model per resource.

Options: `--engine trino|spark|postgres` builds the product on that engine, `--polars` makes gold
a Polars Python model, `--key` names the identifying column (`--key products=sku` for one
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
        duckdb["DuckDB<br/>default"]
        polars["DuckDB with Polars<br/>Python models"]
        trino["Trino"]
        spark["Spark"]
        postgres["Postgres"]
    end
    yml --> engines
    iceberg[("lake<br/>one Iceberg catalog, Lakekeeper")]
    warehouse[("warehouse<br/>Postgres")]
    duckdb --> iceberg
    polars --> iceberg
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
models. `sales/order_items` shows it end to end: a Polars model on DuckDB that joins its own
data to a table Spark built, read by consumers through Trino.

| Engine | Use it when | Limits here |
|---|---|---|
| `duckdb` (default) | The data fits on one machine. Fastest start, no cluster. | Every run rebuilds the table: drop, then create. Readers can briefly miss it, and a build that fails after the drop leaves no table until the next run that succeeds. No incremental models. |
| `duckdb` with `--polars` | The logic is easier in DataFrame code than in SQL. | Same as DuckDB. The model loads its inputs into memory. Column checks happen only in the contract test. |
| `trino` | Queries are large or join many products; you want the engine consumers also query with. | No Python models. Shares the one Trino node with the contract tests. |
| `spark` | You need Spark SQL or already have Spark logic. | Runs as a local session inside the Airflow worker: slow to start and no cluster behind it. |
| `postgres` | The team knows Postgres, or its tools speak it. | Not in the lake: the tables are in the database `warehouse`. Reads only its own landing data; other products read it through Trino. Shares a server with the platform's own databases here. |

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
| `sales/order_items` | duckdb + polars | a Polars model that joins its own lines to the orders and to the Spark-built menu |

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

### What the tables mean

The contract says which columns a table has; `semantic.ossie.yaml` beside it says what they
measure: the metrics, the dimensions and how tables join. It is written in
[Apache Ossie](https://ossie.apache.org/) (incubating), an open format for semantic models,
so a BI tool or an assistant can read the same definitions instead of each making its own.

```yaml
# products/sales/orders/semantic.ossie.yaml
datasets:
  - name: orders__fct_revenue_per_day
    source: lake.sales__gold.orders__fct_revenue_per_day
    fields:
      - name: order_date
        expression: {sql: order_date}
        dimension: {is_time: true}
    metrics:
      - name: net_revenue
        description: Revenue before tax, in dollars.
        expression: {sql: SUM(net_revenue)}
```

The file is optional, and it describes the gold table, so it reads the same whichever engine
built that table. `vend validate` holds it to the format and to a few rules of this platform:

- A field is a column of the contract, under its own name. A calculation belongs in the gold
  model, where it is tested; the contract stays the one place a column is defined.
- A metric aggregates fields of its dataset, is defined by the product that owns the table,
  and has one definition: a name used by two products is refused.
- A model may name a table of another product to join to it, once that product's contract is
  past draft, and defines no metric on it.
- An expression is written once, as portable SQL, with none for a single dialect.

With the catalog switched on, every metric appears in OpenMetadata with its expression, its
owner and the table it is computed from, and a metric that no model defines any more is
removed there.

Ossie is a draft (`0.3.0.dev0`) and may change. The schema it is checked against is a copy
in `vending/vend/schemas/`, pinned on a commit; nothing updates it by itself.

## The catalog: OpenMetadata

Optional. It needs about 2 GB of extra memory; with 8 GB for Docker that is tight, so give it 10 GB. Add this line to `.env` and start again:

```
COMPOSE_PROFILES=catalog
```

```bash
uv run poe up
```

OpenMetadata is then at http://localhost:8585. Sign in through Keycloak as one of the
example people, with `DEMO_USER_PASSWORD` from `.env`; `dave` is the administrator.
OpenMetadata has no local accounts. A first login asks the person to confirm a profile;
the next catalog sync then puts them in the teams of their groups.

After every product run that passed its contract test, the DAG `catalog_sync` brings
OpenMetadata up to date. Unpause it once in Airflow. For each product it sets:

- the tables of all three layers, read through Trino;
- descriptions, test results and lineage from the dbt artifacts, across engines and products;
- a team as owner, the domain and a data product with the gold tables as output ports;
- the data contract, imported from `contract.odcs.yaml`;
- a tag `Engine.<engine>` on every table, because all engines write to the same lake and
  OpenMetadata reads it through Trino only;
- the product's DAG as a pipeline under the service `airflow`, with its four tasks, a link
  to Airflow, and its name on every lineage edge into the product's tables;
- the landing zone folders the DAG fills, as the start of the lineage into bronze;
- on the contract: the owner, the strictest classification of its columns, and the
  outcome of the product's last contract test.

Apps under `apps/` appear as dashboards that read the gold tables they name.

![The app Sales overview in OpenMetadata, with the silver and gold tables it is built on](docs/images/openmetadata-lineage.webp)

The lineage of the app `sales_overview`: silver, the gold tables of two products, and the
app that reads them.

Airflow only holds the token of a bot, `platform-sync`, that may maintain the entities the
sync writes and nothing else: it cannot touch users, roles or policies. The token is valid
for 30 days and renewed on every start.

Not there yet: the status of DAG runs, and results per test case. OpenMetadata cannot run
the contract's tests itself here, so the sync passes on what the DAG found. The sync
describes the DAGs from the product definitions and never reads Airflow itself.

## Development

```bash
uv run poe setup
```

installs the git hooks. They run ruff on Python and sqlfluff on the dbt models, with tool
versions taken from `uv.lock`. SQL uses uppercase keywords and lowercase identifiers.
`uv run poe test` runs the unit tests of the CLI, `uv run poe test-policy` those of the
Trino access rules, and `uv run poe lint` runs every hook. CI runs lint, the unit tests and
`vend validate` on Linux and Windows, and the contract lint and the access rule tests on
Linux; it does not start the stack, so a product run is checked locally with
`uv run poe health`. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest.

There are three lockfiles: `uv.lock` for the tooling in this repository and
`platform/airflow/uv.lock` for what the Airflow tasks run, plus
`platform/airflow/catalog/uv.lock` for the OpenMetadata ingestion. After changing a
`pyproject.toml`, run `uv run poe lock`.

Measured shortly after a run of all products: about 3.9 GB of memory in total, and 5.9 GB
with the catalog profile. Trino is limited to 2 GB, Keycloak to 1 GB, Elasticsearch to 1.5 GB,
OpenMetadata to 2 GB and the Airflow scheduler, in which the tasks run, to 4 GB. Airflow runs
two tasks at once (`AIRFLOW_PARALLELISM` in `.env`); without that, four products at once
filled a Docker of 8 GB. The Airflow image is 4.7 GB because it carries dbt with three
adapters, DuckDB, Polars, PySpark, a JVM and the Iceberg jars.

## Access and secrets

Least privilege is a requirement of this project. What holds today, and is checked by
`uv run poe health`:

- Airflow, Lakekeeper and OpenMetadata each have their own database role, without admin
  rights, that reaches only its own database.
- Object storage has one identity per job: `lakekeeper` for the lake bucket, `ingestion`
  to write the landing bucket and `landing-reader` to read it. Only the access sync holds
  the last two.
- The landing zone has a part per domain, `<domain>/<product>/`. Each round the sync
  derives two temporary keys per domain from those identities, one to write and one to
  read that domain's part and nothing else, and stores them as encrypted Airflow
  connections. They last an hour, so a sync that stops ends the access by itself. The
  factory hands them to the one task that needs them: ingestion gets its domain's write
  key, bronze its read key, silver, gold and the contract test get none. `vend validate`
  refuses a product that reads outside `<domain>/<product>/`.
- A task starts with a fixed list of settings and the keys named above, not with the
  environment of the Airflow service it runs in. The Airflow services and Trino hold no
  secret that belongs to another service, and they mount the repository read-only.
- The Postgres superuser and the storage root key are used by the init containers only.

- The catalog serves nothing without a token from the identity provider, and every action
  needs a grant. Each domain's pipelines run as that domain's own identity, which can read
  and write its own three schemas and nothing else.

- Trino accepts queries only over TLS with a token from the identity provider. A policy
  engine (OPA) decides per user: owners work in their own domain, consumers read its gold
  schema, and nobody else gets in. The catalog sync has a read-only identity of its own.
- A contract test runs as the test identity of the product's own domain. It reads that
  domain's gold as the contract describes it, unmasked and unfiltered, reads nothing of
  another domain and can change nothing. The test's server is set by the platform, not by
  the contract, and `vend validate` refuses a contract that mentions another schema.
- A consumer sees a column only if the contract offers it. Columns the contract classifies
  `confidential` or `restricted` are masked unless the identity provider puts the consumer
  in the group for that classification; columns that are not in the contract are masked too.
- The two ways around a mask or a row filter are closed. Iceberg's metadata tables, such as
  `"orders$files"`, are for the owner of the schema only. The functions of the lake
  catalog are closed to everyone, because `table_changes` returns a table's rows without
  its masks and filters. A schema counts as a domain's only if its name is exactly
  `<domain>__<layer>`.
- A product definition is data, not a template: `vend validate` and the DAG factory refuse
  template markers in the source address and its parameters, a source address inside the
  platform's own network, and a contract outside the product's directory. The address is
  judged by its name, so a public name that resolves to an internal address still passes.

- People log in to Airflow through the identity provider and see and start only the DAGs
  of their own domain.
- Only an administrator of the identity provider changes a person's e-mail address.
  OpenMetadata knows people by it, so a person who could change their own could pick
  someone else's name.
- A sync repeats every two minutes, so leaving a group in the identity provider ends the
  access in Trino and the catalog without a restart. What Trino needs goes first and needs
  only the identity provider. The policy engine refuses everything once that data is five
  rounds old, so a sync that has stopped does not leave yesterday's rights standing;
  `uv run poe health` reports the age.
- A domain that fails in a round does not stop the others, and nothing is withdrawn in a
  round in which a domain failed or in which most domain groups seem to have gone at once.
- A product whose definition does not load keeps its columns masked and shows consumers no
  rows, and gets no DAG. Neither does a product that reads one; the other DAGs stay.
- The secret people are logged in to Airflow with is held by the API server only, the one
  that signs task tokens by the three Airflow services only, and compose has no local
  Airflow administrator.

What does not hold yet, and why this stack is for local development only:

- **Airflow is one zone of trust.** The tasks of every domain run as the same user next to
  Airflow's own secrets. On compose that is the scheduler's container, with the database
  address and the key the connections are encrypted with. On Kubernetes every task has a
  pod of its own, but all of one kind: the operator gives each the database address and
  the secret that signs Airflow's API tokens. The code of a
  product, a dbt Python model for one, is code the platform runs. Handing a task only its
  own keys keeps honest products apart; it does not stop a product that goes looking for
  the keys of another domain. Reviewing what a product's pull request runs is the control
  until tasks of a domain run under an identity of their own.
- Trino reaches the catalog as one identity with rights on the whole warehouse, so the
  policy engine is the only thing between a Trino user and every table.
- The access sync can read the secret of every client in the realm, is the catalog's
  administrator, and holds the two landing zone identities. On Kubernetes it can write
  any ConfigMap and write or delete any Secret in the namespace, though it reads none,
  and the Stackable operator insists on a local Airflow administrator with a password.
- Everyone who can log in to OpenMetadata sees the metadata of every domain.
- On Kubernetes the policy engine answers any pod in the cluster: none can change the
  rules or the groups, but each can read who is in which group.
- A row filter or a column mask does not carry over to the products built from a table.
- Product names are unique across domains, because dbt model names are.
- Keycloak runs in development mode over plain HTTP. All published ports listen on this
  machine only.

### Domains

A domain exists in one place: the identity provider. Locally that is Keycloak, at
<http://localhost:8082> (user `admin`, password `KEYCLOAK_ADMIN_PASSWORD` in `.env`), with an
example realm that has the domains `sales` and `finance`.

| In the identity provider | What the platform makes of it |
|---|---|
| group `domain-<domain>-owner` | schemas `<domain>__bronze`, `__silver`, `__gold`; a catalog role that may read and write them |
| group `domain-<domain>-consumer` | a catalog role that may read `<domain>__gold` |
| client `svc-<domain>` | the identity the domain's DAGs run as, stored as an Airflow connection |
| group `domain-<domain>-tester` and client `svc-<domain>-test` | the identity the domain's contract tests run as |

| group `domain-<domain>-<classification>` | consumers in it see the columns of that classification unmasked |

To add a domain to the local identity provider:

```bash
uv run poe add-domain marketing
```

That creates the three groups and the two clients and lets the access sync read the secrets
of those clients; the sync picks the domain up within two minutes, after which
`uv run vend new marketing <product> ...` gives a product that runs. Running it again
changes nothing, and completes a domain that is half there. It signs in as the realm's
administrator (`KEYCLOAK_ADMIN_PASSWORD` in `.env`), so no component of the platform holds
the right to create a domain. On the cluster the identity provider is on another port:
`VEND_IDP_URL=http://localhost:9082 uv run poe add-domain marketing`.

With an identity provider of your own, make the same by its own means: both clients are
confidential with service accounts enabled; `svc-<domain>` has the default scopes
`lakekeeper` and `trino` and its service account is a member of the owner group;
`svc-<domain>-test` has the scope `trino` and its service account is a member of the tester
group. The sync must be able to read the secrets of both clients and of no others; in
Keycloak that is the permission `access-sync-reads-secrets`, and a domain whose clients are
missing from it makes the sync fail for that domain with a message that says so, while the
other domains go on.

`uv run poe validate-domains` refuses a product whose domain the
identity provider does not know. Removing a group withdraws its rights; schemas and tables
are never dropped. `uv run vend codeowners --org <organisation>` prints a CODEOWNERS file
that makes each domain's owner group the reviewer of its products.

### Classifying columns

Every column in a contract carries a `classification`: `public`, `internal`,
`confidential` or `restricted`. `vend validate` refuses a contract without it.

```yaml
properties:
  - name: name
    classification: confidential
```

### Apps

`apps/sales_overview` is a Streamlit app on two gold tables. It has no rights on the data.
A person logs in through Keycloak and the app sends every query to Trino with that
person's token, so column masks and row filters hold in the app exactly as in a direct
query: `anna` sees the orders of her store and no customer names, `frank` sees no orders.

`app.yml` next to the app says which products it reads. The catalog sync shows the app in
OpenMetadata as a dashboard under the service `streamlit`, at the end of the lineage that
starts in the landing zone.

### Dashboards: Superset

Optional. Add `bi` to the profiles in `.env` and start again:

```
COMPOSE_PROFILES=catalog,bi
```

Superset is then at http://localhost:8088. Sign in through Keycloak as one of the example
people. Superset has no local accounts and no rights of its own on the data. The first
time a chart loads it asks for authorization: one click, after which Superset holds that
person's own token for Trino and sends every query with it. Column masks and row filters
therefore hold in a chart, in SQL Lab and in a dashboard someone else made: `anna` sees
the revenue of her store, `frank` sees none. Results are not cached, so nobody is shown what
was computed for someone else.

Nobody defines a dataset or a metric in Superset by hand. At start, Superset gets one
dataset per gold table that has metrics in its product's `semantic.ossie.yaml`: the
columns come from the contract, the metrics from the model. A product whose contract is
still a draft is not shown. Run `docker compose up superset-init` after changing a
product.

Who sees what follows the groups in the identity provider. Owners and consumers of a
domain get the role `domain-<domain>`, which shows the datasets of that domain; people in
the group `platform-admin` administer Superset; anyone else sees nothing. A role decides
what Superset shows, Trino decides what a query returns.

`platform/superset/dashboards` holds dashboards and their charts as files, in the format
of Superset's own export. The example, Sales revenue, uses only metrics from the model.
To add one: build it in Superset, export it, put the chart and dashboard files there and
set `is_managed_externally: true`. A file that goes takes its dashboard with it; what
people build themselves in Superset is left alone.

The catalog sync reads the same dashboard files and shows each dashboard in OpenMetadata
under the service `superset`, at the end of the lineage: table, metric, dashboard. It
never talks to Superset, so it needs no identity there.

### Filtering rows

A contract can name one column per table that decides which rows a consumer sees:

```yaml
schema:
  - name: orders__fct_orders
    customProperties:
      - property: rowFilter
        value: store_id
```

A consumer then sees the rows whose value they hold a group for in the identity provider:
`domain-<domain>-<column>-<value>`, here `domain-sales-store_id-<id of the store>`. The
group `domain-sales-store_id-all` gives every row; without any such group there are no
rows. Owners and the contract test see everything. The filter holds for that table only:
a product built from it does not inherit it and needs a filter of its own.

### Querying as a person

The example realm has six people: `anna` (consumer of sales, orders of the Philadelphia
store), `bob` (consumer of sales who may see confidential columns and the orders of all
stores), `frank` (consumer of sales, orders of the Brooklyn store), `carol` (consumer of
finance), `erin` (owner of sales) and `dave` (administrator of Airflow). Their password is `DEMO_USER_PASSWORD` in `.env`;
it also logs them in to Airflow. Trino listens on <https://localhost:8081> with a
certificate from a local authority, and takes a token from the client `trino-cli`.
`uv run poe health` runs the same checks as these people and reports what each could do.

After pulling a version that changes roles or identities, `uv run poe up` may ask you to
run `uv run poe clean`, which deletes the local data.

## Architecture

```mermaid
flowchart TB
    subgraph order["Ordering a product"]
        files["contract.odcs.yaml + product.yml<br/>in a pull request"]
        vend["vend CLI<br/>scaffold and validate"]
        factory["DAG factory<br/>one DAG per product"]
        files --> vend --> factory
    end

    subgraph identity["Identity and access"]
        keycloak["Keycloak<br/>domains are groups"]
        sync["access sync<br/>every two minutes"]
        opa["OPA<br/>who reads what,<br/>column masks, row filters"]
        openfga["OpenFGA<br/>rights in the catalog"]
        keycloak --> sync
        sync --> opa
        sync --> openfga
    end

    subgraph run["Apache Airflow: one DAG per product"]
        ingest["ingest<br/>dlt"]
        bronze["dbt_bronze<br/>DuckDB"]
        build["dbt_build, silver and gold<br/>DuckDB, Trino or Spark<br/>Polars in Python models"]
        test["contract_test<br/>datacontract-cli"]
        ingest --> bronze --> build --> test
    end

    subgraph lake["The lake"]
        landing[("landing zone<br/>Parquet files per domain")]
        iceberg[("bronze, silver, gold<br/>Iceberg tables")]
        lakekeeper["Lakekeeper<br/>REST catalog"]
        lakekeeper --- iceberg
    end

    source["source API"] --> ingest
    factory --> run
    ingest --> landing
    landing --> bronze
    bronze -- "as the product's domain" --> lakekeeper
    build -- "as the product's domain" --> lakekeeper
    openfga --> lakekeeper
    sync -- "per domain: roles, identities<br/>and landing zone keys" --> run

    trino["Trino<br/>TLS, tokens only"]
    opa --> trino
    trino --> lakekeeper
    test --> trino
    people["people<br/>gold of their domain"] --> trino
    app["Streamlit app<br/>queries as the person logged in"]
    people --> app --> trino

    subgraph catalog["The shell: OpenMetadata"]
        catalogsync["catalog_sync DAG<br/>in Airflow"]
        openmetadata["OpenMetadata<br/>tables with their engine, contracts and results,<br/>owners, pipelines, apps, and lineage<br/>from landing zone to app"]
        catalogsync --> openmetadata
    end

    test -- "passed" --> catalogsync
    trino --> catalogsync
    landing -. "described in" .-> catalogsync
    app -. "described in" .-> catalogsync
    keycloak -- "login" --> app
    keycloak -- "teams, owners, login" --> openmetadata
    keycloak -- "login" --> run
```

A product is ordered with two files. The DAG factory turns them into a DAG that fetches
the source into the landing zone, builds bronze, silver and gold as Iceberg tables with
the engine the product chose, and tests gold against the contract. Keycloak is the one
place where domains and their members exist; the access sync carries them to the catalog,
to Trino's policies and to Airflow. People read through Trino only, directly or through an
app that queries as them. OpenMetadata is the shell around it all: every table, pipeline,
contract, app and the lineage between them is visible there.

| Concern | Component |
|---|---|
| Orchestration | Apache Airflow 3 |
| Ingestion | dlt |
| Table format and catalog | Apache Iceberg, Lakekeeper (REST catalog) |
| Transformation | dbt Core 1.x with dbt-duckdb, dbt-trino and dbt-spark |
| Engines | DuckDB (default), Trino, Spark, Polars (inside dbt Python models) |
| Data contracts | Open Data Contract Standard v3.1.0, datacontract-cli |
| Metadata | OpenMetadata, fed through its Trino connector |
| Identity | Keycloak (OpenID Connect) |
| Authorization | OpenFGA for the catalog, Open Policy Agent for Trino |

## On Kubernetes with Stackable

The same platform runs on a local Kubernetes cluster, with the
[Stackable](https://stackable.tech) operators running Trino, the policy engine, Airflow and Superset.
Compose stays the default. OpenMetadata is the shell here too: the same products, lineage,
pipelines and contracts show up in it.

```mermaid
flowchart LR
    subgraph stackable["Run by Stackable operators"]
        direction TB
        s_airflow["Airflow<br/>one pod per task,<br/>DuckDB and Spark run in it"]
        s_trino["Trino"]
        s_opa["OPA"]
        s_superset["Superset"]
        s_secret["secret operator<br/>TLS certificates"]
    end

    subgraph plain["Plain manifests"]
        direction TB
        p_keycloak["Keycloak"]
        p_lakekeeper["Lakekeeper + OpenFGA"]
        p_storage["Postgres, object storage"]
        p_om["OpenMetadata + Elasticsearch"]
        p_app["Streamlit app"]
        p_sync["access sync<br/>CronJob"]
    end

    repo["this repository<br/>DAGs, dbt, products, rules"] -- "mounted read-only" --> s_airflow
    env[".env"] -- "scripts/stackable.py" --> secrets["Kubernetes Secrets"]
    p_sync -- "policy data as a ConfigMap" --> s_opa
    p_sync -- "roles and connections" --> s_airflow
    s_opa --> s_trino
    s_secret --> s_trino
    s_airflow --> s_trino
    s_airflow --> p_lakekeeper
    s_trino --> p_lakekeeper
    s_airflow -- "catalog_sync" --> p_om
    p_app --> s_trino
    p_keycloak -- "login and tokens" --> stackable
```

It needs Docker with 16 GB of memory and some 30 GB of free disk, and `kind`, `kubectl`
and `stackablectl` on the path. It was built with kind 0.33, a cluster on Kubernetes 1.37
(the node image is pinned in `deploy/overlays/kind/cluster.yaml`) and stackablectl 1.5. Stop the
compose stack first, because both use the same ports, and run from the repository root:

```bash
uv run poe stackable
```

That makes the cluster, installs the Stackable operators (release 26.11.0), creates `.env`
if there is none, builds the four images and loads them into the cluster, applies the
manifests and waits until everything runs. The first run takes some twenty minutes, most
of it downloading images. It is safe to repeat: after a change to a manifest, the access
rules or an image, run it again.

`uv run poe k3d` is meant to do the same on a k3d cluster (k3d 5.9, Kubernetes 1.35,
`deploy/overlays/k3d`). The cluster itself comes up; the platform has not run on it yet,
see [ADR 0009](docs/adr/0009-k3d-next-to-kind.md).

The services are on fixed addresses on the host, and log in through Keycloak:

| Service | Address |
|---|---|
| Airflow | <http://localhost:8080> |
| OpenMetadata | <http://localhost:8585> |
| Sales overview (Streamlit) | <http://localhost:8501> |
| Superset | <http://localhost:8088> |
| Keycloak | <http://localhost:9082> |
| Trino | `https://localhost:9443`; its certificate names the cluster address, not localhost |

Start the DAGs in Airflow as usual; every task runs in its own pod. After the DAGs
`sales__customers` and `sales__orders` have run, the same access check as on compose runs
with:

```bash
kubectl apply -f deploy/stackable/access-check.yaml && kubectl -n platform logs -f job/access-check
```

| What | Where | How |
|---|---|---|
| Trino 483, where compose runs 484: the newest the operator release offers. OPA 1.20, as on compose | `deploy/stackable/trino.yaml` | Stackable operators; TLS from the secret operator, tokens from Keycloak through a config override |
| Airflow 3.3, where compose runs 3.4: the newest the operator release offers | `deploy/stackable/airflow.yaml` | Stackable operator with the image from `platform/airflow/Dockerfile.stackable`; Kubernetes executor; the same DAG factory and login |
| Postgres, object storage, Keycloak, OpenFGA, Lakekeeper | `deploy/stackable/platform.yaml` | plain manifests, same images and init scripts as compose. Postgres holds the warehouse too |
| Trino catalogs `landing` and `warehouse` | `deploy/stackable/trino.yaml` | the operator's generic connector, with the settings of compose; the keys come from the Secret |
| OpenMetadata, Elasticsearch | `deploy/stackable/openmetadata.yaml` | plain manifests, same login as compose |
| Streamlit app | `deploy/stackable/dashboard.yaml` | plain manifest; queries Trino as the person logged in |
| Superset 6.1, as on compose | `deploy/stackable/superset.yaml` | Stackable operator with its own image; the configuration of compose is appended to the operator's, so login, roles and queries as the person are the same. A Job loads the datasets and dashboards. The operator requires a local administrator; its password is made anew on every run and kept nowhere, there is no form to log in with it, and the Job switches the account off |
| Access sync | `deploy/stackable/access-sync.yaml` | a CronJob; writes the policy data to a ConfigMap, the service identities and landing zone keys to Secrets and Airflow connections, and the domain roles to Airflow |

The manifests are a Kustomize base in `deploy/stackable`, the same for every cluster; what
differs per cluster is an overlay under `deploy/overlays`: `kind` and `k3d` are the local ones.

Secrets go from `.env` into a Kubernetes Secret and are never written into a manifest. The
pods read files straight from the repository, which is mounted into the node, so this
setup is for a local cluster only. All data lives inside the cluster's one node, a Docker
container: there is no backup, and deleting the cluster deletes the data.

```bash
docker stop platform-control-plane
```

pauses the cluster and keeps everything; `docker start platform-control-plane` brings it
back.

```bash
kind delete cluster --name platform
```

removes the cluster and all its data. The Spark product runs Spark inside its task pod, as in
compose, not through the Stackable Spark operator. The log of a task is gone with its pod.

## License

Apache License 2.0, see [`LICENSE`](LICENSE).
