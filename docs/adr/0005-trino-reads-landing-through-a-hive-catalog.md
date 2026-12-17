# 0005 Trino reads landing through a Hive catalog

Status: Accepted (2026-12-17)

## Context

Trino reads tables, not files. To read the Parquet files in landing it needs a catalog
that maps a folder to a table, which is what the Hive connector does, and that connector
needs a metastore to keep the mapping.

## Decision

Trino gets a catalog `landing` on the Hive connector, read-only, with one schema per
domain and one external table per landing folder. The bronze model of a Trino product
declares that table from the columns in its `sources.yml` and selects from it. The
metastore is the connector's file metastore, kept on object storage.

## Alternatives

- A Hive Metastore service (on Kubernetes through the Stackable Hive operator). The
  supported choice for production; it adds a service and a database to run.
- Registering landing files as Iceberg tables. Changes what landing is.

## Tried

Trino 484 with the file metastore: an external table over a landing folder reads both
files, a column missing in one file comes through as null, the file name is available as
`"$path"`, and writing to the table is refused.

## Consequences

- Gap: Trino reads landing with a key of its own that covers every domain. Who may read
  or declare a table in `landing.<domain>` is decided by the policy engine, as for the lake.
- Gap: the file metastore is documented by Trino as meant for development. Production
  replaces it with a Hive Metastore service; the catalog definition is the only thing
  that changes.
- The policy engine sees the folder a table is declared over, and refuses one outside the
  domain's own part of the landing bucket.
- All products share one dbt project, and dbt-spark refuses a project in which a source
  names a catalog. The source of a Trino product therefore names no catalog; a macro adds it.
- The columns of a landing table are declared, so a new source field reaches a Trino
  product only after its `sources.yml` names it.
