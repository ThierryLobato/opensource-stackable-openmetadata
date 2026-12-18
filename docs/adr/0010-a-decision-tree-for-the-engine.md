# 0010 A decision tree advises the engine, the team decides

Status: Accepted (2026-12-18); the order of questions is superseded by
[0012](0012-engines-are-chosen-on-their-strengths.md)

## Context

A product chooses its own engine, and there are four. Until now the choice was an option of
`vend new` that fell back to DuckDB, with a table in the README to read first. Nothing asked
why a product was on its engine, and nothing kept the README, the command line and the
checks saying the same thing.

## Decision

The questions, their order, and what every engine is good and bad at are written down once,
in `vending/vend/engine_tree.py`. Three things read it:

- `vend engine` asks the questions and explains the advice: the path of answers, the
  strengths and limits of the engine that follows, and for every other engine why it did
  not come out. `vend new` does the same when it gets no `--engine`.
- The answers are recorded in `product.yml` as `engine_choice`. `vend validate` notes it,
  without failing, when the engine differs from where the answers lead.
- The tree and the engine table in the README are generated from it; a test fails when
  they differ.

The first question, whether the product reads another domain, comes first because it is a
rule and not a preference: only Trino reads another domain masked and filtered. The others
are ordered from the most specific need to the default.

## Alternatives

- A table to read, as before. It does not ask anything and nobody can tell afterwards
  whether it was read.
- Letting the tree decide. The choice of engine belongs to the team that owns the product;
  a tree that overrules them takes that away for the sake of five questions.
- Scoring every engine on weighted criteria. More precise on paper, but the weights would
  be invented, and a path of yes and no can be read back by anyone.

## Consequences

- `vend new` without `--engine` and without a terminal now stops and asks for `--engine`
  or `--answer`, where it used to pick DuckDB.
- A product may carry answers that no longer match its engine; that shows as a note.
- The questions are few and coarse. They do not weigh cost or the size of a team, and a
  yes to an early question hides the later ones.
- `engine_choice` is what someone answered, not something the platform can check.
