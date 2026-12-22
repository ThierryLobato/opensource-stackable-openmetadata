# 0006 People read Postgres products through Trino

Status: Accepted (2026-12-17)

## Context

Access for people is decided at the front: Trino asks the policy engine, which knows the
person's groups from the identity provider and the classification of every column from
the contracts. Superset and the apps all go through Trino. The contract test did too, until
[0024](0024-the-contract-is-tested-on-the-engine-that-built-it.md).

## Decision

Trino gets a read-only catalog `warehouse` on the Postgres connector. People and
Superset read a Postgres product there, under the same policy as the lake.
Nobody but the domain's own tasks logs in to Postgres itself.

## Alternatives

- People log in to Postgres directly. The access model, column masks included, would have
  to be built a second time in Postgres roles and views, and kept in step.

## Consequences

- One access model for every engine. ClickHouse has a catalog `clickhouse` in the same way
  ([0023](0023-clickhouse-as-a-fifth-engine.md)).
- Gap: Postgres does not see the person, only Trino's role. That role can read the gold
  schemas and nothing else, so the safety net at the data side is coarse: it separates
  layers, not people.
- Trino's role reads the gold of every domain, and a view or a function runs with the rights
  of whoever uses it. An event trigger therefore refuses a domain anything but tables and
  indexes, and every grant. A dbt model on Postgres is a table; `materialized: view` fails.
