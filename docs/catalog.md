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

- the tables of all three layers, read through Trino;
- descriptions, test results and lineage from the dbt artifacts, across engines and products;
- a team as owner, the domain and a data product with the gold tables as output ports;
- the data contract, imported from `contract.odcs.yaml`;
- a tag `Engine.<engine>` on every table and on the product's pipeline. The tag is the
  engine's page in the catalog: it says what the engine is good at and where it stops, and
  lists everything that engine builds. The service a table is under says where it is
  stored, not what built it: OpenMetadata reads the lake through Trino, having no
  connector for Iceberg, so the service `lake` carries the type Trino;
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
