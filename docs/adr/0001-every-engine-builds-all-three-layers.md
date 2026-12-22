# 0001 Every engine builds bronze, silver and gold

Status: Accepted (2026-12-17)

## Context

A product chooses its engine in `product.yml`. Until now that choice started at silver:
bronze was built by DuckDB for every product, because DuckDB reads the Parquet files in
the landing zone with the read-only key of the product's domain. A Trino or Spark product
was therefore partly a DuckDB product, and the choice of engine was not a whole one.

## Decision

The engine a product chooses builds all three layers. DuckDB, Trino, Spark, Postgres and
ClickHouse ([0023](0023-clickhouse-as-a-fifth-engine.md)) are equals: each has a bronze, a silver and a gold template, and each reads landing itself.

An engine that cannot do that on its own is not one. That is why Polars, which was a gold
model inside dbt-duckdb, was taken out (2026-12-18, was 0011): dbt has no adapter for it,
so it could not read landing or write to the lake. It can come back when it can.

## Consequences

- Every model of every product is SQL, in the dialect of its engine. Logic that is easier in
  DataFrame code has no place for now.
- Every engine needs its own way to read Parquet files from object storage; records 0003,
  0004 and 0005 say how.
- The bronze models of the existing Trino and Spark products move to their own engine.
- DuckDB, Spark and ClickHouse read landing with the domain's own temporary key. Trino and Postgres
  are servers: they read with a key of their own and the domain boundary is enforced by
  policy in front of it. That is weaker, and the records for those engines name the gap.
- Engines differ in what they can infer. DuckDB and Spark take every column that lands.
  Trino needs the columns of a landing table declared.
