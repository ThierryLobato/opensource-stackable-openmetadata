# 0008 How engines and storage show in OpenMetadata

Status: Superseded by [0014](0014-a-database-service-per-engine.md); was Accepted (2026-12-17)

## Context

Every table of the lake shows in OpenMetadata under a service called `trino`, because
Trino is what the catalog reads the lake's metadata through. A table built by DuckDB or
Spark therefore looks like a Trino table, and the engine is only a tag on it.

## Decision

Services are named after where the data is, not after what read it: `lake` for the
Iceberg tables and `warehouse` for Postgres. The engine that builds a product shows in
three places for all four engines alike: as a tag on its tables, on the tasks of its
pipeline, and on the dbt models with their SQL.

## Alternatives

- A service per engine. DuckDB and Spark have no server to register, and a table would
  move between services when a product changes engine.

## Consequences

- The service `trino` is replaced, so links to tables in OpenMetadata change once. The
  sync may delete tables but not services, so the catalog bootstrap removes the old one.
- Searching on an engine tag lists everything that engine builds, DuckDB included.
