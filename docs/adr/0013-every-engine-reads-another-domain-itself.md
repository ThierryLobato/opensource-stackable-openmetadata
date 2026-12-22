# 0013 Every engine reads another domain itself

Status: Accepted (2026-12-18); how a direct read is withdrawn is refined by [0015](0015-a-direct-read-is-taken-away-from-where-it-lives.md)

Supersedes the rule for Trino in
[0012](0012-engines-are-chosen-on-their-strengths.md).

## Context

A product that read gold of another domain had to be on Trino. Masks and row filters are
applied by the policy engine, which only Trino reads through; DuckDB and Spark read a table
straight from the lake and get every column and row. That made one engine prescribed, which
four equal engines do not allow.

Looking into it showed a hole as well. The consumer group of a domain gave read on its
whole gold schema in the catalog. A pipeline identity put in that group could read every
table there directly, unmasked and unfiltered; only `vend validate` stood in the way.
Measured: 935 customer names and 800 orders, where Trino gave the same identity masked
names and no orders.

## Decision

Every engine reads another domain itself, with `ref()`, where the table is in its own
store: DuckDB, Trino and Spark in the lake, Postgres in the warehouse, ClickHouse in its own.

An engine that reads directly gets a table whole, so a domain gets a table only when it may
see all of it. The access sync grants read on one gold table to the pipeline identity of
another domain when that identity holds, in the identity provider, the consumer group of
the owning domain, the group of every confidential or restricted column in the table, and
the group that lifts its row filter. In the lake that is a grant on the table in the
catalog, in the warehouse a grant on the table to the role of the reading domain, in
ClickHouse one to its user. The
consumer group by itself gives nothing in the catalog any more.

What each engine reads of another domain, and what rules it out, is part of the engine
tree as limits, beside the strengths.

## Alternatives

- One step for every engine that fetches the table through Trino into the reader's own
  landing zone. The same for all four and masked per column, but a copy per run, and not
  the engine doing the reading. Turned down: the engines should do their own work, so that
  they can be compared.
- Read on the whole gold schema for a consumer domain. Simple, and what there was; it
  gives up masks and row filters.
- The owner publishes a masked copy per kind of reader. The policy would then live in two
  places.

## Consequences

- No engine is prescribed. Trino remains the only one that reads a table of which the
  reader may see a part.
- The identity provider stays the one source: a domain reads what its groups say, through
  Trino and directly alike.
- A rebuilt table is a new table, so a reader in another domain waits for the next round
  of the sync, up to two minutes; its DAG retries for that.
- A gold table with columns outside its contract shows them to a direct reader.
- A product on a lake engine cannot read another domain's tables in the warehouse, nor the
  other way round; the tables of ClickHouse are read by products on ClickHouse only.
