# Development

```bash
uv run poe setup
```

installs the git hooks. They run ruff on Python and sqlfluff on the dbt models, with tool
versions taken from `uv.lock`. SQL uses uppercase keywords and lowercase identifiers.
`uv run poe test` runs the unit tests of the CLI, `uv run poe test-policy` those of the
Trino access rules, and `uv run poe lint` runs every hook. CI runs lint, the unit tests and
`vend validate` on Linux and Windows, and the contract lint and the access rule tests on
Linux; it does not start the stack, so a product run is checked locally with
`uv run poe health`. [CONTRIBUTING.md](../CONTRIBUTING.md) has the rest.

There are three lockfiles: `uv.lock` for the tooling in this repository and
`platform/airflow/uv.lock` for what the Airflow tasks run, plus
`platform/airflow/catalog/uv.lock` for the OpenMetadata ingestion. After changing a
`pyproject.toml`, run `uv run poe lock`.

Measured shortly after a run of all products: about 3.9 GB of memory in total, and 5.9 GB
with the catalog profile. Trino is limited to 2 GB, Keycloak to 1 GB, Elasticsearch to 1.5 GB,
OpenMetadata to 2 GB and the Airflow scheduler, in which the tasks run, to 4 GB. Airflow runs
two tasks at once (`AIRFLOW_PARALLELISM` in `.env`); without that, four products at once
filled a Docker of 8 GB. The Airflow image is 4.7 GB because it carries dbt with three
adapters, DuckDB, Polars, PySpark, a JVM and the Iceberg jars.
