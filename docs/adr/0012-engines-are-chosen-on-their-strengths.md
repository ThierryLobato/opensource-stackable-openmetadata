# 0012 Engines are equals, chosen on what each is good at

Status: Accepted (2026-12-18); the rule for Trino is superseded by
[0013](0013-every-engine-reads-another-domain-itself.md); its questions are refined by
[0016](0016-the-engine-tree-on-measured-facts.md)

Supersedes the order of questions in
[0010](0010-a-decision-tree-for-the-engine.md) and adds to
[0008](0008-engines-and-storage-in-the-catalog.md).

## Context

The four engines were meant as equals, and three things said otherwise.

- DuckDB was the fallback: the default of `engine` in `product.yml`, and the end of the
  tree for whoever said no to everything. It was the one engine nobody had to choose.
- The tree of 0010 excluded. It asked for a reason to leave DuckDB, in a fixed order, and
  the first yes won; an engine's strengths played no part beyond the one question that led
  to it.
- In OpenMetadata an engine was a tag that said "Built by dbt on duckdb" and nothing else,
  while the service of the lake carries the type Trino. Two engines looked like systems and
  two like labels.

## Decision

**No default.** `engine` is required in `product.yml`, and `vend new` never picks one by
itself.

**The questions are the strengths.** Every engine has the same number of strengths, each
written as a statement about a product that is true or not. The advice is the engine with
the most statements that hold; `vend engine` shows the count for all four. On a tie, or
when no statement holds, there is no advice and the team chooses from what is shown.

**One rule stays outside the count.** A product that reads another domain's gold runs on
Trino, because only Trino reads it masked and filtered. `vend validate` already refuses
the others there, so this is asked first and settles it.

**An engine has a page in the catalog.** The tag `Engine.<name>` carries what the engine is
good at and where it stops, from the same data as the command line and the README. It is on
the tables and on the pipeline of every product, so the page of a tag lists what that
engine builds. The services `lake` and `warehouse` say in their description which engines
build into them.

## Alternatives

- Keeping the fixed order and giving DuckDB a question of its own. Every engine would have
  a reason, but the order would still decide between two engines that both fit.
- Weights per strength. 0010 turned this down because the weights would be invented; that
  still holds. Counting statements that hold needs no weights and can be read back.
- A service of type Iceberg for the lake, so that no engine is the face of the storage.
  Tried: the ingestion library of OpenMetadata 2.1.1 has no Iceberg connector. The lake
  stays under a service that reads through Trino, with a description that says so.
- A service per engine. A table belongs to one service in OpenMetadata, and that is where
  it is stored (0008).

## Consequences

- A `product.yml` without `engine` no longer loads. All products here name theirs.
- `vend new` without a terminal needs `--engine`, or answers that lead to one engine.
- There is not always an advice. That is the price of having no default, and it is shown
  rather than hidden.
- `engine_choice` records statements, with new names; the three products that had answers
  were rewritten.
- The statements are few and equal in weight. A team for which one of them matters more
  than two others chooses against the count, and `vend validate` notes it without failing.
- The type of the service `lake` still reads Trino in the catalog.
