# 0024 The contract is tested on the engine that built the product

Status: Accepted (2026-12-22)

Changes the contract test of [0006](0006-people-read-postgres-products-through-trino.md);
what that record says about people stands.

## Context

An engine built a product's three layers by itself, and then the contract test read the
result through Trino. A run on DuckDB, Spark, Postgres or ClickHouse therefore failed when
Trino was down, and the choice of an engine was not a whole one.

## Decision

The contract test runs on the product's own engine, for all five. From the landing zone up
to and including the test, a run needs its own engine and no other.

- The contract stays in the language of its readers: the types and SQL of Trino, because
  people read there. `platform/access/check_contract.py` translates both to the engine
  with sqlglot. A rule that has no translation fails the test; it is not skipped.
- The test connects with the engine's part of the dbt profile, as the test identity of the
  product's domain. In each store that identity reads the domain's gold and nothing else.
- A check that ends in a warning or could not be done counts as failed.

## Alternatives

- Testing through Trino, as it was. One dialect and the view the reader has, but every
  product depends on Trino.
- A contract per engine dialect. Moving a product to another engine would then change its
  contract, and with it what its readers were promised.

## Consequences

- A product keeps its contract when it changes engine.
- The test identity needs a right in each store: a role in the catalog of the lake, a role
  in the warehouse and a user in ClickHouse. Its token reaches the catalog besides Trino.
- Gap: the test no longer goes the way the reader goes. A fault in Trino's catalog or in
  the policy is not found by it; `poe health` checks those.
- Gap: a rule runs with the semantics of the engine. Where two engines round or divide
  differently, the outcome is that of the engine the product is on.
- Gap: datacontract-cli has no way in for a DuckDB connection with the lake attached, so the
  script replaces two of its inner functions. Its version is pinned for that reason.
- People still read through Trino, and OpenMetadata lists the tables in the lake through
  it. Neither is part of a product's run.
