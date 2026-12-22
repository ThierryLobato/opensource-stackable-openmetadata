# 0023 ClickHouse as a fifth engine, on its own storage

Status: Accepted (2026-12-22)

Builds on [0001](0001-every-engine-builds-all-three-layers.md),
[0006](0006-people-read-postgres-products-through-trino.md) and
[0012](0012-engines-are-chosen-on-their-strengths.md).

## Context

None of the four engines is made for one kind of product: totals over very many rows, and
events that keep coming in. ClickHouse is. It stores a table column by column, sorted on a
key, and reads only the columns and the parts of the table a query needs. It is open source
(Apache 2.0) and dbt has an adapter for it.

An engine here is an equal: it reads the landing zone itself, builds bronze, silver and
gold, and reads other products in its own store.

## Decision

`engine: clickhouse` builds a product with dbt-clickhouse in ClickHouse's own MergeTree
tables, one database per domain and layer (`sales__gold`). That is a third store, next to
the lake and the warehouse.

- Bronze reads the landing zone with `s3()`, through a named collection per domain. The
  access sync puts the domain's temporary read key in it every round. The domain may use
  the collection and cannot read the key.
- Every domain has a user that works in its own three databases, and a test user that reads
  its gold. Only the access sync logs in as administrator. Passwords are derived, not kept.
- People read through Trino, in a read-only catalog `clickhouse`, under the same policy as
  the other stores.
- In OpenMetadata it is a database service of its own, read with OpenMetadata's connector
  for ClickHouse by a user that sees which tables exist and reads none.

## Alternatives

- ClickHouse on the Iceberg tables of the lake. One store less, but it gives up the storage
  that makes ClickHouse fast, and dbt-clickhouse builds MergeTree tables.
- ClickHouse as a layer on top of gold, for serving only. Then it is no engine: another one
  would have to build its products.
- Its operator on Kubernetes. Meant for a cluster of servers; here it is one, so it runs as
  Postgres does.

## Consequences

- A product in ClickHouse is not in the lake: products on another engine cannot read it, nor
  the other way round. The engine tree has that as a limit.
- Text shows as text in Trino only with `clickhouse.map-string-as-varchar`, and Trino does
  not read the finer time types, so `_loaded_at` is a `DateTime`, to the second.
- Trino hands ClickHouse simple totals and does the rest itself, so a person who queries
  through Trino does not get all of its speed.
- One more server: some 0.2 GB of memory at rest, limited to 1.5 GB on compose.
- Gap: one server without a replica or a backup, like the other stores here.
- Gap: ClickHouse sees Trino's user, not the person, as Postgres does (0006). That user reads
  the gold of every domain, and a view reads with its rights. A domain gets no table engine
  but MergeTree, yet ClickHouse cannot refuse it a view. The access sync closes one to Trino
  within two minutes and fails its round. A user of Trino per domain would end this; it
  takes a catalog per domain, which changes the address of every table.
- Gap: traffic to it is plain HTTP inside the platform's network, as it is to Postgres.
