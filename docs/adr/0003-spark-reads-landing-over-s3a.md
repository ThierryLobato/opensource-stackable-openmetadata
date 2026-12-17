# 0003 Spark reads landing over s3a with the domain's temporary key

Status: Accepted (2026-12-17)

## Context

Spark writes Iceberg through the catalog's own file access. Reading plain Parquet files
from the landing zone needs the Hadoop S3A file system, which the image did not carry.

## Decision

The Airflow image gets `hadoop-aws` and the two AWS SDK modules it misses next to the
Iceberg bundle (`s3-transfer-manager`, `apache-client`), each pinned on version and
checksum. The bronze task passes the temporary read key of the product's domain as
per-bucket S3A settings for the landing bucket only.

## Tried

With a key limited to one domain: both files of a resource were read, a column that only
one file has came through with `mergeSchema`, the file name is available as
`_metadata.file_path`, and another domain's path was refused by the object store.

## Consequences

- The domain boundary stays where it is for DuckDB: at the object store, by the key.
- Three more jars to keep in step with the Spark and Iceberg versions.
