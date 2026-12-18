# 0016 The engine tree on measured facts

Status: Accepted (2026-12-18)

Refines the questions of [0012](0012-engines-are-chosen-on-their-strengths.md); how the
tree advises stays as 0012 decided.

## Context

A team review found that some questions of the engine tree were not true, or could not
be answered:

- "Is the data more than one machine can hold?" sent a team to Trino, which runs on one
  node here as well.
- "Must readers never miss the table while it is rebuilt?" ruled out DuckDB only, on an
  assumption.
- Each engine's two strengths overlapped, so a team that already preferred an engine
  answered yes twice; one strength was leading, another credited one engine with what two
  can do.
- The tree said that products on other engines read Postgres through Trino; no product
  does.
- `vend validate` allowed a `ref()` to the other store within one domain, which then
  failed at the build.
- The diagram had fifteen questions and could not be followed.
- Whether an engine can load incrementally was not in the tree at all.

## Decision

- Limits and statements about the engines rest on what was measured on k3d:
  - Built anew in full, a table is missing for about 0.2 seconds on DuckDB and on Trino,
    read ten times a second through Trino; not on Spark, which replaces the table and
    keeps it, nor on Postgres, which renames it in one transaction.
  - Every engine loads a model incrementally and keeps the table: `delete+insert` on
    DuckDB, `merge` on Trino, Spark and Postgres. Trino needs `views_enabled=false`,
    because the lake's catalog takes no view from it. The finance example products show
    it on all four.
- The store is the boundary, not the domain: a product reads other products only in its
  own engine's store, and `vend validate` holds every `ref()` to that. A test keeps the
  limits and that rule the same.
- One limit about size is gone. Growing by adding machines is a strength of Trino.
- Every engine has two strengths that do not overlap: one about the work, one about the
  team or where the product is going.
- What holds on every engine is said once, for all four, not under one of them.
- The README shows the limits as a matrix of engines, and the strengths as statements.

## Consequences

- A product that must always be readable is advised Spark or Postgres, or loads
  incrementally.
- The questions in `engine_choice` have new names; the example products were answered
  again.
- Trino on the cluster needed its heap at half its memory limit, as on compose: with 80%
  the kernel stopped it on a `merge` of ten rows.
