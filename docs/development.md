# Development

```bash
uv run poe setup
```

installs the git hooks. They run ruff on Python and sqlfluff on the dbt models, with tool
versions taken from `uv.lock`, and they look for a password, key or token in the text of
every file. What that scan may pass is listed in `.secrets.baseline`: names of Secrets
and the passwords of the spike. A real finding is taken out of the change; only a false
one is added to the list, with `uv run detect-secrets scan --baseline .secrets.baseline`. SQL uses uppercase keywords and lowercase identifiers.
`uv run poe test` runs the unit tests of the CLI, the deployment scripts and the platform's own scripts, `uv run poe test-policy` those of the
Trino access rules, and `uv run poe lint` runs every hook. [CONTRIBUTING.md](../CONTRIBUTING.md) has the rest.

## What CI covers

Every change reaches `main` through a pull request, and merges when the check `CI passed`
is green. That check succeeds only when every job below did.

A pull request runs only the jobs its paths call for: `scripts/ci_areas.py` holds which
paths start which job, and a test keeps it in step with the workflow. Lint and unit tests
always run. A push to `main` is weighed the same way, on the paths it brought. A change to
the workflow, to that script or to the tooling runs everything, and so does the weekly
run. A change to the docs alone runs lint and unit tests.

| Job | What it proves |
|---|---|
| Lint, tests and product definitions | ruff, sqlfluff and the lockfiles; the unit tests of the CLI and the deployment scripts; `vend validate`; `.env` can be generated. On Linux and Windows |
| Contracts | every data contract lints |
| Access rules | the tests of the Trino rules pass, and the rules are strict, formatted Rego |
| Shell scripts and workflows | shellcheck on the init scripts, actionlint on the workflows |
| Images, dbt project and DAGs | the compose file is valid; every overlay and cluster directory renders and keeps nothing of another kind of cluster; all images build; dbt parses on all five engines; every product becomes a DAG |
| The platform starts and passes its health check | the quickstart from nothing, with the catalog and Superset, and then `uv run poe health`: every service, a dbt connection per engine as a domain's pipeline, the access sync, and the least-privilege probes |

Not covered, so checked by hand before a change that touches it:

- A product run. The products ingest from a public API that CI should not depend on, so
  no DAG runs and no contract test runs against data. The two probes that need a gold
  table, of Trino and of Superset, say `partly checked` on an empty platform and leave
  out what people see in a table.
- The catalog sync and the Superset sync against data, for the same reason.
- Kubernetes. The manifests are rendered and tested as text; nothing is applied to a
  cluster, with or without the Stackable operators, and neither OpenShift, a Haven
  cluster nor Argo CD is touched.
- Of the code under `platform/` the access sync, the catalog sync and its bootstrap, the
  DAG factory and the login of the app have unit tests, in `platform/tests`: what they
  give, take away and write, against services that exist only in the test. The Superset
  sync, the ingestion script and the settings of Airflow and Superset are exercised only
  by the health check.
- Windows runs lint and unit tests only.

There are three lockfiles: `uv.lock` for the tooling in this repository and
`platform/airflow/uv.lock` for what the Airflow tasks run, plus
`platform/airflow/catalog/uv.lock` for the OpenMetadata ingestion. After changing a
`pyproject.toml`, run `uv run poe lock`.

Measured shortly after a run of all products: about 3.9 GB of memory in total, and 5.9 GB
with the catalog profile. That was before ClickHouse, which takes some 0.2 GB at rest and is limited to 1.5 GB.
Trino is limited to 2 GB, Keycloak to 1 GB, Elasticsearch to 1.5 GB,
OpenMetadata to 2 GB and the Airflow scheduler, in which the tasks run, to 4 GB. Airflow runs
two tasks at once (`AIRFLOW_PARALLELISM` in `.env`); without that, four products at once
filled a Docker of 8 GB. The Airflow image is 4.7 GB because it carries dbt with five
adapters, DuckDB, PySpark, a JVM and the Iceberg jars.
