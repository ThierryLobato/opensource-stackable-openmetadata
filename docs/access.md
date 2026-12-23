# Access and secrets

Least privilege is a requirement of this project. What holds today, and is checked by
`uv run poe health`:

- Airflow, Lakekeeper and OpenMetadata each have their own database role, without admin
  rights, that reaches only its own database.
- Object storage has one identity per job: `lakekeeper` for the lake bucket, `ingestion`
  to write the landing bucket, `landing-reader` to read it and `artifacts` for what runs
  leave for the catalog. Only the access sync holds the last three.
- The landing zone has a part per domain, `<domain>/<product>/`. Each round the sync
  derives two temporary keys per domain from those identities, one to write and one to
  read that domain's part and nothing else, and stores them as encrypted Airflow
  connections. They last an hour, so a sync that stops ends the access by itself. The
  factory hands them to the one task that needs them: ingestion gets its domain's write
  key, bronze its read key, silver, gold and the contract test get none. `vend validate`
  refuses a product that reads outside `<domain>/<product>/`.
- What a run leaves for the catalog, dbt's artifacts and the outcome of the contract test,
  goes to a bucket `artifacts`, under `<domain>/<product>/`. The sync derives a key per
  domain that can only write that domain's part, which the build and the contract test
  get, and one key that can only read, which the catalog sync gets. A domain's key cannot
  read what it wrote, nor list the bucket.
- In ClickHouse every domain has a user of its own, that works in its own three databases.
  It reads the landing zone through a named collection that holds the domain's temporary
  read key. The user may use that collection and not see the key, and ClickHouse fetches
  from no other address than the object store.
- A task starts with a fixed list of settings and the keys named above, not with the
  environment of the Airflow service it runs in. The Airflow services and Trino hold no
  secret that belongs to another service, and they mount the repository read-only.
- The Postgres superuser and the storage root key are used by the init containers only.

- The catalog serves nothing without a token from the identity provider, and every action
  needs a grant. Each domain's pipelines run as that domain's own identity, which can read
  and write its own three schemas.
- A pipeline reads a table of another domain straight from the lake, the warehouse or ClickHouse
  only where it may see all of it. Read that way a table comes whole, so the sync grants one
  table at a time, read-only and in gold only, to a domain whose pipeline identity holds
  every group that would show it the whole table through Trino as well: the consumer group
  of the other domain, the group of each `confidential` or `restricted` column in the
  table, and the group that lifts the table's row filter. A table with a classification
  the policy engine does not know, or a row filter on a column it lacks, is read directly
  by nobody. A consumer group by itself gives nothing in the catalog.
- What a domain holds directly is read from those stores themselves, so
  leaving a group ends the grant in the next round, and so does a table leaving every
  contract. A right in Postgres that the owning domain did not give cannot be taken away
  by the sync; it is reported and fails the round.
  - Gap: a table that is built anew is a new table to the catalog and to Postgres, so a
    reader in another domain gets it back in the round after the build, up to two minutes
    later. The DAG of such a reader retries its build for that reason. In ClickHouse a
    right goes by the name of the table, so there a reader keeps it.
  - Gap: a gold table can hold columns its contract does not name. Through Trino those are
    masked; read directly they come along.
  - Gap: a domain with a right to part of a table reads none of it directly. Only a
    product on Trino reads it, masked and filtered.

- The identity provider names itself the same in every token, after the address the
  browser uses, whatever name a request comes in under. `poe health` asks it under three
  names and expects one issuer.
- Trino accepts queries only over TLS with a token from the identity provider. A policy
  engine (OPA) decides per user: owners work in their own domain, consumers read its gold
  schema, and nobody else gets in. The catalog sync has a read-only identity of its own.
- A contract test runs on the engine that built the product, as the test identity of the
  product's own domain in the store that engine writes to: a member of the domain's
  `tester` role in the lake catalog, a role `test_<domain>` in the warehouse, a user
  `test_<domain>` in ClickHouse. It reads that domain's gold unmasked and unfiltered, reads
  neither its bronze and silver nor anything of another domain, and can change nothing. The
  test's server is set by the platform, not by the contract, and `vend validate` refuses a
  contract that mentions another schema.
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
  platform's own network, and a contract outside the product's directory or named with
  anything but letters, digits, `.`, `_`, `-` and `/`. Domain and product directories
  must be lowercase snake_case, as they reach task commands too. The address is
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
- Every round leaves a record of how it ended: when it started and finished and, if it
  failed, why. That data's age cannot tell, as it is written first. `uv run poe health`
  fails on a last round that failed and on one that did not come, and names the last
  round without failures. The records live beside the policy data: in the policy engine
  on compose, on Kubernetes in the ConfigMaps `access-sync-last-round` and
  `access-sync-last-success`. A reason is kept as the log has it, without command lines.
- A store that is down does not stop the products on the other engines. A round makes and
  stores every domain's keys first, with the identity provider and the object store alone;
  after that the lake's catalog, the warehouse and ClickHouse each fail on their own, and
  the round is reported as failed.
  - Gap: Keycloak, the object store and Postgres stay shared. Without the first two there
    are no keys, and the one Postgres server also holds the databases of Airflow, Keycloak
    and the catalog.
  - Gap: that most domain groups are gone at once shows only against the roles in the lake's
    catalog. While that is down, a wrong answer of the identity provider ends the direct
    reads in the warehouse and in ClickHouse; they come back with the next right answer.
  - Gap: on compose the first round after a start has to succeed before the rounds repeat,
    so every store has to be up then; a stack that already runs goes on without one.
- A domain that fails in a round does not stop the others. Nothing is withdrawn in a round
  in which most domain groups seem to have gone at once; in a round in which a domain
  failed only the direct reads of another domain's tables are.
- A product whose definition does not load keeps its columns masked and shows consumers no
  rows, and gets no DAG. Neither does a product that reads one; the other DAGs stay.
- The secret people are logged in to Airflow with is held by the API server only, the one
  that signs task tokens by the three Airflow services only, and compose has no local
  Airflow administrator.

What does not hold yet, and why this stack is for local development only:

- **On compose Airflow is one zone of trust.** The tasks of every domain run as the same
  user in the scheduler's container, with the database address and the key the connections
  are encrypted with. The code of a product, a dbt Python model for one, is code the
  platform runs. Handing a task only its own keys keeps honest products apart; it does not
  stop a product that goes looking for the keys of another domain. Reviewing what a
  product's pull request runs is the control there. On Kubernetes that code runs in a pod
  that has nothing of Airflow and only the keys its task needs
  ([ADR 0022](adr/0022-product-code-runs-in-a-pod-without-airflow.md)).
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
- Trino reads the gold of every domain in Postgres and in ClickHouse with one user per
  store, and a view reads with the rights of whoever queries it. In Postgres a domain can
  therefore make tables and indexes only: no view, no function, no policy, and it can give
  no right to anyone. In ClickHouse who may make a table may also make a view, or a table
  over another one, and that cannot be refused. The sync takes everything in gold that is
  not a plain table away from Trino, and its round fails; until then, at most two minutes,
  a product can show gold of another domain there, unmasked, to who may read its own. Reviewing
  a product's pull request is the control in between.
- A source address is judged once, by name: a source that redirects, or whose next page
  points elsewhere, is followed.
- A failed round is reported, not acted on: nobody is told unless someone runs
  `uv run poe health`, and on Kubernetes unless someone reads the ConfigMap or the Jobs.
- Product names are unique across domains, because dbt model names are.
- Keycloak runs in development mode over plain HTTP. All published ports listen on this
  machine only.

## Domains

A domain exists in one place: the identity provider. Locally that is Keycloak, at
<http://localhost:8082> (user `admin`, password `KEYCLOAK_ADMIN_PASSWORD` in `.env`), with an
example realm that has the domains `sales` and `finance`.

| In the identity provider | What the platform makes of it |
|---|---|
| group `domain-<domain>-owner` | schemas `<domain>__bronze`, `__silver`, `__gold`; a catalog role that may read and write them |
| group `domain-<domain>-consumer` | reading `<domain>__gold` through Trino; nothing in the catalog |
| client `svc-<domain>` | the identity the domain's DAGs run as, stored as an Airflow connection on compose and as a Secret on Kubernetes |
| group `domain-<domain>-tester` and client `svc-<domain>-test` | the identity the domain's contract tests run as; in the catalog it may read the domain's gold and nothing else |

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

### A realm from an earlier release

The realm is imported once, when the identity provider first starts. What a later release
changes in `platform/keycloak/realm.json` does not reach a realm that already runs:

```bash
uv run poe update-realm
```

It signs in as the realm's administrator, as `add-domain` does, and sets what is the
platform's own: the addresses a browser may come back to, the groups
of the platform's service accounts and the realm's switches. It adds a membership and
takes none away, because the identity provider says who is in a group. `uv run poe health`
names what is behind, without an administrator's right: it asks for a redirect address as
a browser would and reads the groups with the client that may only look.

## Classifying columns

Every column in a contract carries a `classification`: `public`, `internal`,
`confidential` or `restricted`. `vend validate` refuses a contract without it.

```yaml
properties:
  - name: name
    classification: confidential
```

## Apps

`apps/sales_overview` is a Streamlit app on the gold tables of three products. It has no rights on the data.
A person logs in through Keycloak and the app sends every query to Trino with that
person's token, so column masks and row filters hold in the app exactly as in a direct
query: `anna` sees the orders of her store and no customer names, `frank` sees no orders.

`app.yml` next to the app says which products it reads. The catalog sync shows the app in
OpenMetadata as a dashboard under the service `streamlit`, at the end of the lineage that
starts in the landing zone.

## Dashboards: Superset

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

## Filtering rows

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

`rowFilter` is the only custom property a table may carry. `vend validate` refuses any
other name there, so a misspelt `rowfilter` stops the product and does not leave the
table without its filter.

## Querying as a person

The example realm has six people: `anna` (consumer of sales, orders of the Philadelphia
store), `bob` (consumer of sales who may see confidential columns and the orders of all
stores), `frank` (consumer of sales, orders of the Brooklyn store), `carol` (consumer of
finance), `erin` (owner of sales) and `dave` (administrator of Airflow). Their password is `DEMO_USER_PASSWORD` in `.env`;
it also logs them in to Airflow. Trino listens on <https://localhost:8081> with a
certificate from a local authority, and takes a token from the client `trino-cli`.
`uv run poe health` runs the same checks as these people and reports what each could do.

After pulling a version that changes roles or identities, `uv run poe up` may ask you to
run `uv run poe clean`, which deletes the local data.
