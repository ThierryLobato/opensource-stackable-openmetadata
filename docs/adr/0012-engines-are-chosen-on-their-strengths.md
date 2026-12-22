# 0012 Engines are equals, chosen on what each is good at

Status: Accepted (2026-12-18). Takes in 0010 (a decision tree for the engine) and 0016 (the
tree on measured facts), which are gone. What an engine may read of another domain is in
[0013](0013-every-engine-reads-another-domain-itself.md).

## Context

A product chooses its own engine, and there are five. The choice began as an option of
`vend new` that fell back to DuckDB, with a table in the README to read first. Nothing asked
why a product was on its engine. A first decision tree (0010) did ask, but in a fixed order
that looked for a reason to leave DuckDB: the first yes won, and whoever said no to
everything got the one engine nobody had to choose. A review of its questions then found
some that were not true, some that overlapped, and none about loading incrementally.

## Decision

**The questions are written down once**, in `vending/vend/engine_tree.py`. `vend engine`
asks them and explains the advice; `vend new` does the same when it gets no `--engine`;
the tree and the table in the docs are generated from it, and a test fails when they
differ.

**The README opens with it.** An earlier drawing had fifteen questions and could not be
followed, and the tables that replaced it did not show how a choice comes about. The tree
now has five steps. What speaks for and against each engine is a table further down.

**The advice advises, the team decides.** The answers are recorded in `product.yml` as
`engine_choice`. `vend validate` notes it, without failing, when the engine differs from
where the answers lead.

**No default.** `engine` is required in `product.yml`, and `vend new` never picks one by
itself.

**The tree ends in one engine.** It is walked from the top and the first step that holds
names the engine. The order goes from what leaves one engine (reading part of another
domain's table, reading the warehouse), by what a team already has (Postgres, Spark), to
the size of the work, where Trino and DuckDB each need a reason of their own. So there is
no engine for whoever says no to everything: then there is no advice and the team chooses.

Until 2026-12-22 the advice was the engine with the most strengths that held, and a tie had
none. That was even-handed, but it could not be drawn as a tree that ends somewhere, and a
team that asks which engine to take was left without an answer.

**The strengths** are two per engine, one about the work and one about the team or where the
product is going, that do not overlap.

**Limits rule out, and rest on what was measured** on k3d:

- Built anew in full, a table is missing for about 0.2 seconds on DuckDB and on Trino, read
  ten times a second through Trino; not on Spark, which replaces the table and keeps it,
  nor on Postgres, which renames it in one transaction.
- Every engine loads a model incrementally and keeps the table: `delete+insert` on DuckDB,
  `merge` on Trino, Spark and Postgres. Trino needs `views_enabled=false`, because the
  lake's catalog takes no view from it. ClickHouse
  copies the table and swaps it in ([0023](0023-clickhouse-as-a-fifth-engine.md)). The finance
  example products show it on all five.

What holds on every engine is said once, for all five, not under one of them.

**The store is the boundary, not the domain.** A product reads other products only in its
own engine's store, and `vend validate` holds every `ref()` to that. A test keeps the
limits and that rule the same.

## Alternatives

- A table to read. It asks nothing, and nobody can tell afterwards whether it was read.
- Letting the tree decide. The choice belongs to the team that owns the product.
- Counting the strengths that hold, as it was. See above.
- Weights per strength. More precise on paper, but the weights would be invented.

## Consequences

- The order decides where two engines fit: a product with Spark code that also runs every
  hour is advised Spark. The explanation still shows what holds for the other engines, and
  the team may choose one of those.
- There is no advice where nothing holds. That is the price of having no default.
- `vend new` without a terminal needs `--engine`, or answers that lead to one engine.
- The statements are few. They do not weigh cost or the size of a team.
- `engine_choice` is what someone answered, not something the platform can check.
- A product that must always be readable is advised Spark, or Postgres where it is for
  Postgres, or it loads incrementally.
