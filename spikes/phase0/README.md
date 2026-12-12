# Phase 0 spikes

Throwaway proof that the core architecture works. Not the platform itself.

What it shows:

1. dbt-duckdb, dbt-trino and dbt-spark each write an Iceberg table into the same
   Lakekeeper REST catalog, and each engine reads the tables written by the others.
2. A dbt Python model using Polars reads a Spark-written table and writes Iceberg.
3. An ODCS v3.1.0 contract lints and passes `datacontract test` against Trino.
4. OpenMetadata catalogs the tables through its Trino connector, links the dbt
   artifacts of all three engines into one lineage graph, and imports the contract.

## Run it

Requires Docker with at least 6 GB of memory.

```bash
docker compose up -d --build
```

```bash
docker compose exec runner bash -c "cd dbt && dbt build --target duckdb --select duck_orders --target-path target_duckdb"
```

```bash
docker compose exec runner bash -c "cd dbt && dbt run --target trino --select trino --target-path target_trino"
```

```bash
docker compose exec spark-runner bash -c "cd dbt && dbt run --target spark --select spark --target-path target_spark"
```

```bash
docker compose exec runner bash -c "cd dbt && dbt build --target duckdb --select duck --target-path target_duckdb"
```

```bash
docker compose exec -e DATACONTRACT_TRINO_USERNAME=contract -e DATACONTRACT_TRINO_PASSWORD= runner bash -c "cd contract && datacontract test duck_orders.odcs.yaml --server trino"
```

The order matters: the models form the chain duckdb -> trino -> spark -> polars.

## OpenMetadata

The OpenMetadata part uses the project's own compose file, which is not committed.
Download `docker-compose-postgres.yml` from the OpenMetadata 2.1.1 release as
`openmetadata/docker-compose.om.yml`, start `postgresql`, `elasticsearch`,
`execute-migrate-all` and `openmetadata-server` from it, and connect the server to the
`spike0_default` network with the alias `openmetadata-server`. `openmetadata/render.py`
then writes the ingestion workflows to `openmetadata/generated/`; it needs the
ingestion bot's encrypted token in `openmetadata/generated/bot_token.enc`.

All credentials in this directory are local defaults for a disposable stack.
