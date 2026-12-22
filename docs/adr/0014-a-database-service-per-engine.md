# 0014 A database service per engine in OpenMetadata

Status: Accepted (2026-12-18)

Takes the place of 0008 (services named after the store), which is gone.

## Context

A table used to be under the service of where it is stored: `lake` or `warehouse`. What
built it was a tag. In the list of databases Trino and Postgres then looked like systems,
by the type of those two services, and DuckDB and Spark were not there at all. For four
engines that are equals that is the wrong picture, and the question it left open is the
one people ask first: who built this table?

## Decision

Every engine is a database service: `duckdb`, `trino`, `spark`, `postgres`,
`clickhouse`. A service holds
the tables its engine builds. Below it is a database named after where they are stored,
`lake`, `warehouse` or `clickhouse`, so a table's address says both:
`duckdb.lake.sales__gold.orders__fct_orders`.

The catalog sync reads the lake through Trino once per lake engine, each time for the
tables of that engine's products; a table belongs to the product its name starts with. The
page of a service carries what the engine is good at and where it stops, from the same
data as the command line and the README. The tag `Engine.<name>` stays, on tables and on
pipelines.

## Alternatives

- Services per store with a tag per engine, as before. It answers where a table is and
  hides two of the four engines from the list of databases.
- Both: a table under its store and again under its engine. The same table would be in the
  catalog twice, with its lineage and its contract on one of the two.

## Consequences

- The services `duckdb` and `spark` carry the type Trino, because that is how OpenMetadata
  reads them: it has no connector for Iceberg, DuckDB or Spark over this lake.
- A product that changes engine gets new tables in the catalog under the other service;
  what people wrote on the old ones in OpenMetadata does not move with them.
- The lake is read three times in a sync instead of once.
- The services `lake` and `warehouse` go: the sync removes their tables, the bootstrap the
  empty services.
