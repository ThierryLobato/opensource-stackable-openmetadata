# 0002 Postgres as a fourth engine, in a `warehouse` database

Status: Accepted (2026-12-17)

## Context

DuckDB, Trino and Spark all write Iceberg tables into the lake. Postgres cannot: it is an
engine and a store in one. Teams still ask for it, because it is what they know and what
many tools speak.

## Decision

A product with `engine: postgres` is built by dbt-postgres in a database `warehouse`, in
the schemas `<domain>__bronze`, `<domain>__silver` and `<domain>__gold`, the same names
the lake uses. The database lives on the Postgres server the platform already runs.

## Alternatives

- A Postgres server of its own for the warehouse. Cleaner, and what production should
  have; left out here to keep the local stack small.
- Postgres writing Iceberg through an extension. Not a plain dbt-postgres product any more.

## Consequences

- A Postgres product is not in the lake. A lake product reads it through Trino only
  (record 0006); a Postgres product reads only what is in the warehouse.
- Gap: the warehouse shares a server with the metadata of the platform's own services. A
  heavy query on a product competes with them. Each has its own database and roles, so
  the data is separated; the resources are not.
