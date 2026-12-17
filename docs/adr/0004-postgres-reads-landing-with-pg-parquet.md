# 0004 Postgres reads landing with pg_parquet

Status: Accepted (2026-12-17)

## Context

Postgres has no way of its own to read Parquet files from object storage, and record 0001
asks that Postgres builds its own bronze.

## Decision

The warehouse runs Postgres with the extension pg_parquet, which adds
`COPY ... FROM 's3://...'`. A loading function, owned by a role that alone may read from
object storage, copies the files of one landing folder into a raw table and records the
file each row came from. It only accepts a folder of the calling role's own domain.

## Alternatives

- pg_duckdb. Reads Parquet as well, but it does so by running DuckDB inside Postgres,
  which blurs the very choice between the two engines.
- Let the ingestion task write into Postgres. Then landing is no longer the one place
  where raw data arrives, and the Postgres product skips a layer the others have.
- A foreign data wrapper for Parquet on S3. Fewer maintained options, none packaged.

## Tried

pg_parquet 0.6.2 on Postgres 17 against the S3-compatible store used here: listing a
folder, reading a file's schema and copying with a wildcard work; a path outside the
key's policy is refused. Copying fails when a file lacks a column of the table, so the
loading function copies file by file with the columns that file has.

## Consequences

- Gap: the Postgres server holds one read-only key for the whole landing bucket. The
  domain boundary is the loading function, not the object store.
- The extension is not in the PostgreSQL project's own package repository. It comes from
  the Pigsty repository, a third party, pinned on version. That is a supply-chain choice
  to revisit: building from source in CI is the alternative.
- The platform builds and maintains its own Postgres image.
