# 0006 People read Postgres products through Trino

Status: Accepted (2026-12-17)

## Context

Access for people is decided at the front: Trino asks the policy engine, which knows the
person's groups from the identity provider and the classification of every column from
the contracts. Superset, the apps and the contract test all go through Trino.

## Decision

Trino gets a read-only catalog `warehouse` on the Postgres connector. People, Superset
and the contract test read a Postgres product there, under the same policy as the lake.
Nobody but the domain's own tasks logs in to Postgres itself.

## Alternatives

- People log in to Postgres directly. The access model, column masks included, would have
  to be built a second time in Postgres roles and views, and kept in step.

## Consequences

- One access model for every engine.
- Gap: Postgres does not see the person, only Trino's role. That role can read the gold
  schemas and nothing else, so the safety net at the data side is coarse: it separates
  layers, not people.
