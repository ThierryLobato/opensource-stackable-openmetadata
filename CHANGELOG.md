# Changelog

What changed for someone who runs or builds on the platform. Changes that are not in a
release yet are under Unreleased.

A line that starts with **Fresh start** changes something a running stack keeps in its
volumes. After pulling it, run `uv run poe clean` and `uv run poe up` (compose), or delete
and recreate the cluster; both throw the data away.

## Unreleased

### Upgrading from 0.2.0

A stack that runs 0.2.0 can keep its data:

1. Pull, then `uv run poe up`. It adds the new settings to `.env`, builds the images, and
   the init steps add what is new to Postgres and to object storage.
2. `uv run poe update-realm`. The realm is imported once, so what this release changed
   in it does not arrive by itself: the exact addresses a browser may come back to, the groups that let
   the pipelines of finance read gold of sales, protection against guessing passwords, and
   the scope with which the contract test reads the lake itself. For a domain you added
   yourself, run the command that added it again; it gives its test client that scope.
3. `uv run poe health`. It says so when the realm is behind.

Step 2 was tried on a realm set back to what 0.2.0 imported. That step 1 leaves the data
of 0.2.0 in place was read from the init scripts and not run from a 0.2.0 stack. A fresh
start, `uv run poe clean` and `uv run poe up`, works as before and throws the data away.

### Added

- ClickHouse as a fifth engine, equal to the others: `engine: clickhouse` builds bronze,
  silver and gold with dbt-clickhouse in ClickHouse's own tables. It is in the engine tree,
  in Trino as the catalog `clickhouse`, in OpenMetadata as a database service, and on
  Kubernetes. Built for totals over very many rows. `sales/product_sales` and
  `finance/prices_clickhouse` show it. See ADR 0023.
- The README opens with the decision tree for the engine and tells the platform from that
  choice. What speaks for and against each engine is one table.
- `poe update-realm` (`vend idp update`) brings a realm that already runs in line with `realm.json`, and
  `poe health` says when a realm is behind. It adds and never takes a membership away.
- A hook that looks for a password, key or token in the text of every file, with
  detect-secrets. It runs at a commit and, with the other hooks, in CI.
- A diagram of the infrastructure in the README, `docs/infrastructure.drawio.png`: every
  service, the stores and the four ways the platform runs.
  It opens in draw.io for editing.
- An overlay for OpenShift, `deploy/overlays/openshift`, and `poe openshift` to bring the
  platform up on the cluster `oc` is logged in to. Pods take the repository through
  git-sync, the browser comes in through Routes, images come from the cluster's registry,
  and every pod takes the user OpenShift gives it. Tested on k3d and under an arbitrary
  user; not yet on OpenShift. See `docs/openshift.md` and ADR 0017.
  After a team review: the platform's own code is held at the deployed commit
  while products follow the branch; `--admin` does the cluster administrator's part and
  the rest runs as a project administrator; logging in works behind the router; nothing
  enters the namespace but the router; Keycloak runs in production mode with only the
  platform's realm on its Route; the access sync keeps running when the repository does
  not answer.
- `deploy/overlays/haven`: the platform on a cluster that follows Haven, with an Ingress
  and a certificate per service, usable on OpenShift with `deploy/components/openshift`
  (ADR 0021). `deploy/argocd` holds an Application and a project bound to one namespace.
  Neither has run behind an ingress controller or in an Argo CD.
- `docs/haven.md`: where the platform stands against Haven and Haven+, and what following
  Haven+ through Argo CD would mean (ADR 0020). A reading, not a run.
- The access sync records how every round ended, and `poe health` fails on a last round
  that failed or did not come. Before, a round that failed after writing the policy data
  looked healthy. On Kubernetes the record is in the ConfigMap `access-sync-last-round`.
- `poe openshift --cluster <name>` writes the manifests of `deploy/clusters/<name>`,
  filled in for the cluster, into the repository for Argo CD to deploy, in place of
  applying them; `deploy/clusters/crc` is for OpenShift Local. The script builds for the
  architecture of the cluster's nodes. Not yet run on a cluster.
- A bucket `artifacts`: a run leaves dbt's artifacts and the outcome of its contract test
  there, with a key that only writes its own domain's part, and the catalog sync fetches
  them with a key that only reads. Task pods no longer need to share a volume for it.
- Postgres as a fourth engine. A product with `engine: postgres` is built by dbt-postgres in
  a database `warehouse`, under a role of its own domain; people read it through the Trino
  catalog `warehouse`, under the same policy as the lake. `sales/supplies` is the example.
- Architecture decision records in `docs/adr`.
- Advice on the engine, from what each engine is good at. Every engine has two strengths,
  each a statement about the product; `vend engine` asks them, walks a tree that
  ends in one engine and shows what holds for all four. `vend engine --compare` shows the
  four side by side. `vend new` without `--engine` asks the same and records the answers
  in `product.yml` as `engine_choice`; `vend validate` notes it when a product's engine
  differs from what its answers call for. The README's diagram and engine table are
  generated from the same data.
  Each engine also says how it stores its tables, and that Delta Lake is not offered.
- Limits are part of the choice of engine. Each is a question about the product, and a yes
  rules out the engines that cannot do it; the strengths then decide among the rest.
- Every engine reads gold of another domain itself, with `ref()`, where that table is in
  its own store. A domain `finance` shows it with one product per engine.
- In OpenMetadata every engine has a page: the tag `Engine.<name>` says what the engine is
  good at and where it stops, and is on the pipeline of a product as well as on its tables.
  Every engine is also a database service of its own (`duckdb`, `trino`, `spark`,
  `postgres`) with the tables it builds, and under it a database that says where they are
  stored (`lake` or `warehouse`).
- A k3d overlay next to kind (`deploy/overlays/k3d`, `uv run poe k3d`).
- The sales overview app and the Superset dashboard show the supplies product, read from
  the warehouse through Trino.

### Changed

- A second `uv run poe k3d` or `stackable` loads only the images whose build a node does
  not hold yet, removes earlier builds from the nodes, and stops before building when
  Docker's disk has less than 12 GB free. `--reload` loads every image anyway.
- Trino on compose asks the policy engine about the resources and column masks of a query
  in one request each, as it already did on Kubernetes. The rules are the same.
- Silver reads bronze twice instead of three times and no longer joins it to itself, in
  the models and in what `vend new` writes for Spark, ClickHouse and Postgres. A Trino
  model that selects every column keeps the join: Trino cannot leave a column out of a star.
- `vend validate` reads every product once: 3.1 s became 0.4 s for twelve products.
- `uv run poe health` asks Airflow for the domain identities once for all five dbt
  targets, and checks each warehouse role in one step.
- CI: a push to main runs the jobs of the paths it brought, like a pull request; the
  weekly run still does everything. The health check is tried twice, not eight times.
- The Airflow image is built once on compose, not once per service.
- On a local cluster Superset gets 768Mi and the Airflow webserver 1Gi; a cluster overlay
  keeps 1536Mi for both.
- The contract test runs on the engine that built the product, no longer through Trino. A
  product needs no other engine than its own, from the landing zone up to and including its
  contract test. Contracts stay as they are. See ADR 0024.
- The access sync has unit tests: what it gives a domain, what it takes away, and that a
  round in which a domain fails or most domains vanish withdraws nothing it should keep.
- The catalog sync and its bootstrap have unit tests: which tables each engine's service
  holds, what a product's tables, contract and pipeline get, and what the sync's bot may do.
- The DAG factory and the login of the app have unit tests: which key reaches which task,
  that a task gets nothing of the worker or of another domain, and that a login state
  that was changed, made elsewhere or is too old is refused.
- `vend validate` refuses a `ref()` it cannot follow: two arguments, a variable or a
  version. A ref in a comment no longer counts as a read of another product.
- On kind and k3d a second run restarts what runs an image that was built anew, and
  waits for an init job that still runs instead of removing it halfway.
- Every change reaches `main` through a pull request. CI ends in one check, `CI passed`,
  that stands for all its jobs and is the one a merge waits for.
- CI starts the platform as the quickstart does, with the catalog and Superset, and runs
  the health check against it. It also runs shellcheck on the init scripts, actionlint
  on the workflows and a strict check of the access rules.
  [What CI covers](docs/development.md#what-ci-covers) lists what it still leaves out.
- The image builds try a download again when the server it comes from refuses for a
  moment; one such refusal by Maven Central failed a build.
- A pull request runs only the jobs of CI that its paths call for; `scripts/ci_areas.py`
  holds the mapping.
- Every pod of the platform runs as a user that is not root, with the default seccomp
  profile, no way to gain privileges and no capabilities, on every cluster. Postgres and
  object storage ran as root. On a cluster made before this, once:
  `kubectl -n platform exec deploy/s3 -- chown -R 1000:1000 /data`.
- Every part of the platform on Kubernetes reads its settings from a Secret of its own,
  `env-<name>`, holding only the keys its manifests name. Before, one Secret held all of
  `.env`. The scripts make them and remove the old one.
- `poe cluster` is `poe openshift` for any cluster: without Routes it takes
  `deploy/overlays/haven`, logs in nowhere and wants `--domain` and `--registry`.
- What the OpenShift overlay shares with any other cluster moved to
  `deploy/components/cluster`. Its NetworkPolicy also lets in an ingress controller in
  the namespace `ingress-nginx`.
- Keycloak offers metrics on its management port.
- The identity provider has one name in every token, the one the browser uses, whatever
  address a request comes in on (ADR 0019). Before, a `Host` header decided it. Services
  still fetch tokens and keys inside the network; Lakekeeper and OpenFGA accept the name
  beside it. Superset and the app no longer set a `Host` header. Sessions and tokens from
  before are refused once: log in again.
- The redirect addresses in the realm come from the environment, with localhost as
  default, so a cluster can give its own.
- The engine tree rests on what was measured (ADR 0012). Its limits read as a matrix of
  engines; each engine has two strengths that do not overlap, written as statements; what
  holds on every engine is said once. The question about size is gone, and growing by
  adding machines is a strength of Trino. Readers miss a table built anew in full on DuckDB
  and Trino, not on Spark or Postgres. The questions have new names: `reads_lake`,
  `reads_warehouse`, `on_a_laptop`, `scale_out`, `spark_code`, `to_a_cluster`; the example
  products were answered again.
- Every engine can load a model incrementally, and the tree says how per engine. The four
  finance example products load their gold table incrementally.
- `vend validate` refuses a `ref()` to the other store within a domain too, where it used
  to fail at the build.
- Trino on Kubernetes has its heap at half its memory limit, as on compose. With 80% the
  kernel stopped it under a `merge`.
- `docs/architecture.md` shows the current platform: bronze on the product's engine, the
  warehouse, the three Trino catalogs, direct reads per table, Superset, and a database
  service per engine in OpenMetadata.

- The README is the start only: the catalog, access, architecture, Kubernetes, the
  semantic model and development each have a page under `docs/`.
- No engine is the default. `engine` is required in `product.yml`, and `vend new` without
  `--engine` asks, or without a terminal wants `--engine` or answers that lead to one
  engine. Where nothing in the tree holds there is no advice and the team chooses.
- Every engine builds bronze itself; it was DuckDB's work for every product. Spark reads the
  landing zone over s3a, Trino through a catalog `landing`, Postgres with pg_parquet. The
  bronze of `sales/menu` and `sales/stores` moved to their own engine.
- In OpenMetadata a table is under the service of the engine that built it, at
  `<engine>.<store>.<schema>.<table>`; the catalog bootstrap removes the services `lake`
  and `warehouse` that were there in between. A
  pipeline's tasks name the engine. The catalog bootstrap removes the former service.
- New settings in `.env.example`; `uv run poe env` adds them to an existing `.env`. Postgres
  runs from an image of this repository, with the extension pg_parquet.
- The Kubernetes manifests are a Kustomize base with an overlay per cluster
  (`deploy/overlays/kind`). The bucket, warehouse and region names are written in the
  manifests; `uv run poe stackable` stops when `.env` names others.
- **Security.** The consumer group of a domain no longer gives anything in the catalog. It
  gave read on the whole gold schema, so a pipeline identity in that group could read every
  table there straight from the lake, past the masks and row filters. A pipeline of another
  domain now gets one table at a time, and only one it may see whole; the access sync
  withdraws the old right in its first round.
- **Security.** A direct read of another domain's table is withdrawn from where it lives.
  The access sync reads every right on the gold tables of the lake and the warehouse and
  takes away what the contracts and the identity provider do not call for, also on a
  table of a product that was deleted or broke, and also in a round in which a domain
  failed. A table with a classification the policy engine does not know is read directly
  by nobody. `USAGE` on a gold schema in Postgres goes with the last table read in it. A
  failure on one table is reported and fails the round. See ADR 0015.
- **Security.** A contract path in `product.yml` may hold only letters, digits, `.`, `_`, `-`
  and `/`, and domain and product directories must be lowercase snake_case. They reach a
  task's command, where a template marker would have been rendered by Airflow.
- `vend validate` no longer wants a product that reads another domain to be on Trino. It
  wants the table to be in the store of the product's own engine.
- The questions of `vend engine` have new names; `engine_choice` of the example products
  was rewritten.

### Security

- OpenMetadata signs its tokens with a key pair of the installation's own, the new setting
  `OPENMETADATA_SIGNING_KEY`. Before, it used the key that is public in its repository, with
  which anyone who could reach it could sign as an administrator. `poe up` and the cluster
  scripts add the setting to an existing `.env`; it does not start without. Everyone logs in
  again, and the catalog sync gets its new token from `catalog-init`.
- In Postgres a domain makes tables and indexes only: no views, functions or policies, and it
  gives no rights. A view made before stays and Trino no longer reads it. In ClickHouse a
  domain makes MergeTree tables, and what else stands in gold is closed to Trino by the
  access sync, which fails its round. Trino reads every gold with one user, so a view could
  show the gold of another domain past its masks and row filters. See docs/access.md for
  what is left of this in ClickHouse.
- On Kubernetes the code of a product runs in a pod that has nothing of Airflow: no token,
  no setting, no way to Airflow, to the Kubernetes API or, unless it builds there, to
  Postgres. It gets the keys its task needs from Secrets; Airflow no longer holds the keys
  of a domain, and the access sync removes the ones it has. Before, a task could ask
  Airflow for the identity of any domain. Compose is unchanged. See ADR 0022. The volume
  `airflow-work` is no longer used; on a cluster that is upgraded, remove its claim by hand.
  Build the images anew first: DuckDB's extension `avro` is now in them, where every DuckDB
  task fetched it from the internet before.
- `vend validate` refuses a custom property on a table that the platform does not read.
  A misspelt `rowFilter` passed before, and the table was then shown without its filter.
- The task that keeps OpenMetadata in step gets the settings it names and no longer the
  whole environment of the Airflow worker.
- In the warehouse the access sync now decides on every right to read a gold table and
  to use a gold schema, not only on those of other domains: a grant a pipeline gave to
  `PUBLIC` or to a role nobody knows is taken away in the next round. The schema that
  holds the loading function is open to the domains' roles only, no longer to everyone.
  On a cluster that is upgraded, products on Postgres cannot load until the sync has run
  once after the database's init job.
- A login returns to one exact address per service; the realm no longer accepts any path
  below a service's address. This holds for a realm that is imported anew: in an existing
  realm, set the redirect addresses of the clients `airflow`, `superset`, `dashboard` and
  `openmetadata-ui` by hand.
- On OpenShift and on a Haven cluster nothing leaves the namespace but name lookups, HTTPS
  to the internet for the pods that fetch the repository or a source, and the Kubernetes
  API for Airflow and the access sync. [On OpenShift](docs/openshift.md#not-covered) says
  what that leaves open.

### Removed

- Polars. `vend new --polars` and the Polars gold template are gone, and the image no longer
  carries the library. A Polars model ran inside dbt-duckdb, so it was never an engine of
  its own beside the four. The gold table of `sales/order_items` is now built in SQL on
  DuckDB, with the same columns.

### Known gaps

- The warehouse and the two Trino catalogs in the Kubernetes manifests have run on k3d, not
  on kind.
- A local cluster needs some 30 GB of Docker disk; on less it fills the disk.

### Fixed

- One store that is down no longer stops the products on every engine. The access sync gave
  up its round when ClickHouse, the warehouse or the lake's catalog did not answer, and the
  keys that every product needs ended within the hour. It now makes and stores those keys
  first and lets each store fail on its own; the round is still reported as failed.
- The catalog bootstrap gives the sync's bot a new token every time it runs. OpenMetadata
  answered with the one it had, which ended 30 days after the first start.
- The quota for OpenShift asks 32 GiB of memory instead of 24: the platform with two tasks
  at work asked for more than the quota gave, so a task's pod could be refused. A test adds
  up what the manifests ask. On a cluster that has the quota, apply it again with `--admin`.
- A DuckDB build that fails leaves the table as it was. The table was dropped before the
  new one was made, so a failed build left the product, and whoever reads it, without it.
- Superset asks for authorization again once a person's session at the identity provider
  has ended. It kept showing an error from the identity provider instead.

- The catalog sync no longer fails while a product has not been built yet. Its metrics and
  the dashboards on them are shown, and get their lineage in the first sync after the build.

- Elasticsearch has 1 GB of heap on Kubernetes instead of 512 MB. With the tables of all
  example products it ran full and refused requests, and the catalog sync failed on that.

## 0.2.0 - 2026-12-15

A semantic model per product, Superset on top of it, and a command to add a domain.

### Added

- `uv run poe add-domain <name>` (`vend domain`) creates a domain in the local identity
  provider: its groups, its two clients and the permission that lets the access sync read
  their secrets.

- A product can say what its tables mean in `semantic.ossie.yaml`, in the Apache Ossie
  format: metrics, dimensions and joins. `vend new` writes a first version, `vend validate`
  checks it against the contract, and the catalog shows each metric with the table it is
  computed from. The five example products have one.

- Apache Superset as an optional service (`COMPOSE_PROFILES=...,bi`). It logs people in
  through the identity provider and sends every query to Trino with that person's own
  token. Its datasets and metrics come from the contracts and the semantic models, with a
  role per domain and an example dashboard. On Kubernetes the Stackable operator runs it.
  OpenMetadata shows each dashboard after the tables and metrics it is built on.
  **Fresh start**: the realm gets a client for Superset and Postgres a database; the
  cluster also gets a port for it.

### Changed

- The local Postgres accepts 200 connections instead of 100; with every profile on, the
  services' pools used them all.

### Fixed

- The Sales overview app keeps a person logged in. It could never renew a token, so it
  asked for a new login every few minutes.

- The catalog sync no longer fails when it runs again before a product has run again; it
  tried to record the same contract test outcome twice.

## 0.1.0 - 2026-12-13

The first release: everything up to this point.

### Changed

- **Fresh start.** The gold tables of `customers`, `stores` and `menu` are dimensions and
  are named `<product>__dim_<resource>`. The old `__fct_` tables stay behind in a lake that
  is not started fresh.
- **Fresh start.** `customers` has typed columns `customer_id` and `customer_name`;
  `order_items` has `list_price` instead of `price`, gains `store_id` and `order_date`, and
  holds only the lines of orders in the orders product.
- `product.yml` starts with `apiVersion: v1`. Add that line to existing product files.
- Silver holds the latest load only, so a record that is gone at the source disappears.
  Ingestion fails when the source answers with no rows.
- Every gold table has `_loaded_at`, and all engines work in UTC.
- **Fresh start.** Keycloak 26.8. Its Admin REST API only accepts a token that carries the
  scope `kc-admin-api`; the realm now declares that scope and gives it to the two clients
  that read groups. The access sync asks for a separate token for that API. Reading a
  client's secret now takes the right to manage that client, so the realm has fine-grained
  admin permissions switched on and the sync may manage the domain clients and no others;
  a new domain's clients have to be added to that permission. A realm is imported once, so a running stack keeps the old realm and
  its access sync stops working until the stack is started fresh.
- Base images are pinned on digest, the Iceberg jars are checked against their checksum
  and GitHub Actions are pinned on commit.

### Added

- `orders__fct_revenue_per_day`: net and gross revenue per store per day, defined once.
- `vend new --kind dim|fct` and `--key resource=column`.
- `vend validate` holds a product to its contract: a dbt test for every column the contract
  calls required or unique, no `SELECT *` in gold once the contract is past draft, and a
  contract past draft says what a consumer needs. A product reads another product only
  through its contract, and another domain only on Trino. An app reads active contracts.
- CI builds the images, parses the dbt project on every engine and imports the DAGs.
- Renovate configuration for lockfiles, images, actions and the Stackable release.
