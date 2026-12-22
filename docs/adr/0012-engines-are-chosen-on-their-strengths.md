# 0012 Engines are equals, chosen on what each is good at

Status: Accepted (2026-12-18). Takes in 0010 (a decision tree for the engine) and 0016 (the
tree on measured facts), which are gone. What an engine may read of another domain is in
[0013](0013-every-engine-reads-another-domain-itself.md).

## Context

A product chooses its own engine, and there are four. The choice began as an option of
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

**The README draws it.** An earlier drawing had fifteen questions and could not be
followed, and the tables that replaced it did not show how a choice comes about. The
drawing now has six steps: limits that rule out the same engines are one question, and the
strengths are a single step at the end. What speaks for and against each engine is a table
under it.

**The advice advises, the team decides.** The answers are recorded in `product.yml` as
`engine_choice`. `vend validate` notes it, without failing, when the engine differs from
where the answers lead.

**No default.** `engine` is required in `product.yml`, and `vend new` never picks one by
itself.

**The questions are the strengths.** Every engine has two, one about the work and one about
the team or where the product is going, that do not overlap. The advice is the engine with
the most statements that hold. On a tie, or when none holds, there is no advice and the
team chooses from what is shown.

**Limits rule out, and rest on what was measured** on k3d:

- Built anew in full, a table is missing for about 0.2 seconds on DuckDB and on Trino, read
  ten times a second through Trino; not on Spark, which replaces the table and keeps it,
  nor on Postgres, which renames it in one transaction.
- Every engine loads a model incrementally and keeps the table: `delete+insert` on DuckDB,
  `merge` on Trino, Spark and Postgres. Trino needs `views_enabled=false`, because the
  lake's catalog takes no view from it. The finance example products show it on all four.

What holds on every engine is said once, for all four, not under one of them.

**The store is the boundary, not the domain.** A product reads other products only in its
own engine's store, and `vend validate` holds every `ref()` to that. A test keeps the
limits and that rule the same.

## Alternatives

- A table to read. It asks nothing, and nobody can tell afterwards whether it was read.
- Letting the tree decide. The choice belongs to the team that owns the product.
- Weights per strength. More precise on paper, but the weights would be invented; counting
  statements that hold can be read back by anyone.
- A fixed order with a question of its own for DuckDB. The order would still decide between
  two engines that both fit.

## Consequences

- There is not always an advice. That is the price of having no default, and it is shown
  rather than hidden.
- `vend new` without a terminal needs `--engine`, or answers that lead to one engine.
- The statements are few and equal in weight. A team for which one matters more than two
  others chooses against the count. They do not weigh cost or the size of a team.
- `engine_choice` is what someone answered, not something the platform can check.
- A product that must always be readable is advised Spark or Postgres, or loads
  incrementally.
