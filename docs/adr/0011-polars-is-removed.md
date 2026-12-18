# 0011 Polars is removed; four engines, all in SQL

Status: Accepted (2026-12-18)

## Context

A product could ask for a gold model in Polars with `vend new --polars`. The platform showed
that as a variant of DuckDB: the product's engine was `duckdb`, its tables carried the tag
of DuckDB, and the decision tree ended in "DuckDB with a Polars model". That is how it ran,
because dbt has no Polars adapter: a Polars model is a Python model inside dbt-duckdb, where
DuckDB reads the inputs and writes the result and Polars does the work in between.

DuckDB and Polars are two engines, and presenting one inside the other said something that
is not so. Making Polars an engine of its own would not hold either: it cannot read the
landing zone or write to the lake by itself within dbt, so it could not build all three
layers as [0001](0001-every-engine-builds-all-three-layers.md) asks of an engine.

## Decision

Polars goes: the option, the template, the library in the image, and the question about
DataFrame code in the decision tree of
[0010](0010-a-decision-tree-for-the-engine.md), which now has four questions. The gold
table of `sales/order_items`, the one Polars model there was, is built in SQL on DuckDB.

## Consequences

- Every model of every product is SQL, in the dialect of its engine.
- Logic that is easier in DataFrame code has no place on the platform for now.
- `vend validate` and the dependency reader still accept a Python model in a product's
  gold layer; nothing scaffolds one any more.
- Polars can come back as an engine when it can build all three layers on its own.
