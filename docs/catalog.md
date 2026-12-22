# The catalog: OpenMetadata

Optional. It needs about 2 GB of extra memory; with 8 GB for Docker that is tight, so give it 10 GB. Add this line to `.env` and start again:

```
COMPOSE_PROFILES=catalog
```

```bash
uv run poe up
```

OpenMetadata is then at http://localhost:8585. Sign in through Keycloak as one of the
example people, with `DEMO_USER_PASSWORD` from `.env`; `dave` is the administrator.
OpenMetadata has no local accounts. A first login asks the person to confirm a profile;
the next catalog sync then puts them in the teams of their groups.

After every product run that passed its contract test, the DAG `catalog_sync` brings
OpenMetadata up to date. Unpause it once in Airflow. For each product it sets:

- the tables of all three layers, under a database service named after the engine that
  built them: `duckdb`, `trino`, `spark`, `postgres` or `clickhouse`. Below the service is a database
  that says where the tables are stored, `lake`, `warehouse` or `clickhouse`, so the address of a table
  reads `<engine>.<store>.<schema>.<table>`. The page of a service says what its engine is
  good at and where it stops;
- descriptions, test results and lineage from the dbt artifacts, across engines and products;
- a team as owner, the domain and a data product with the gold tables as output ports;
- the data contract, imported from `contract.odcs.yaml`;
- a tag `Engine.<engine>` on every table and on the product's pipeline, with the same
  text, so that the pipelines of an engine are found with its tables. OpenMetadata reads
  the lake through Trino, having no connector for Iceberg, DuckDB or Spark: the services
  `duckdb` and `spark` therefore carry the type Trino. Their name says what built the
  tables. Postgres and ClickHouse it reads with connectors of its own;
- the product's DAG as a pipeline under the service `airflow`, with its four tasks, a link
  to Airflow, and its name on every lineage edge into the product's tables;
- the landing zone folders the DAG fills, as the start of the lineage into bronze;
- on the contract: the owner, the strictest classification of its columns, and the
  outcome of the product's last contract test.

Airflow only holds the token of a bot, `platform-sync`, that may maintain the entities the
sync writes and nothing else: it cannot touch users, roles or policies. The token is valid
for 30 days and renewed on every start.

Not there yet: the status of DAG runs, and results per test case. OpenMetadata cannot run
the contract's tests itself here, so the sync passes on what the DAG found. The sync
describes the DAGs from the product definitions and never reads Airflow itself.
