"""One DAG per data product, derived from products/<domain>/<product>/product.yml.

Each DAG has the same four tasks: land the source data, build bronze and then silver and
gold with dbt on the product's engine, and check the result against its contract.

A product that reads another product's tables has no schedule of its own: it starts
once every product it reads has finished a run that passed its contract test.
"""

import logging
import os
import shlex
from datetime import datetime, timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset

from vend import naming
from vend.dependencies import missing_upstream, upstream_products
from vend.product import Engine, Product, load_product, product_directories

PLATFORM = Path(os.environ.get("PLATFORM_DIR", "/opt/platform"))
PYTHON = "/opt/platform-venv/bin/python"
TASK_TIMEOUT = timedelta(hours=1)
RETRY_DELAY = timedelta(minutes=2)
# Where a task writes dbt's artifacts and the contract test's outcome, before it leaves
# them in the artifacts bucket for the catalog sync.
TARGET = Path(os.environ.get("DBT_TARGET_DIR", PLATFORM / "dbt" / "target"))
# What a task gets from the worker it runs in: where things are, never a key. The worker's
# own secrets, its database address and the key its connections are encrypted with, are
# not handed down. This is no wall: a task is still a process of the worker's user.
INHERITED = (
    "PATH",
    "HOME",
    "LANG",
    "TZ",
    "JAVA_HOME",
    "PLATFORM_DIR",
    "DBT_PROFILES_DIR",
    "DBT_PROJECT_DIR",
    "DBT_LOG_PATH",
    "LANDING_BUCKET",
    "S3_ENDPOINT",
    "S3_REGION",
    "LAKE_CATALOG_URI",
    "LAKE_TOKEN_URI",
    "LAKE_WAREHOUSE",
    "TRINO_HOST",
    "TRINO_PORT",
    "TRINO_CA",
)

log = logging.getLogger(__name__)


def task_env(**own: str) -> dict[str, str]:
    return {name: os.environ[name] for name in INHERITED if name in os.environ} | own


def ingest_command(product: Product) -> str:
    source = product.spec.source
    args = [
        PYTHON,
        str(PLATFORM / "ingestion" / "rest_api_to_landing.py"),
        "--domain",
        product.domain,
        "--product",
        product.name,
        "--base-url",
        source.base_url,
    ]
    for resource in source.resources:
        args += ["--resource", resource]
    for key, value in source.params.items():
        args += ["--param", f"{key}={value}"]
    return shlex.join(args)


def dbt_command(product: Product, target: str, layers: tuple[str, ...]) -> str:
    # Every product and target gets its own target directory so concurrent runs never
    # share dbt's manifest and partial-parse files.
    dbt = PLATFORM / "dbt"
    return shlex.join(
        [
            "dbt",
            "build",
            "--target",
            target,
            "--select",
            *(f"path:{product.model_path}/{layer}" for layer in layers),
            # A test that also needs another product's table runs with the product that
            # reads that table, not with the one that is read.
            "--indirect-selection",
            "buildable",
            "--project-dir",
            str(dbt),
            "--target-path",
            str(TARGET / product.dag_id / target),
        ]
    )


# Trino takes a ready-made token, so the task fetches one for its identity first.
def with_trino_token(variable: str, command: str) -> str:
    return (
        f"{variable}=$(python {PLATFORM}/access/access_token.py) && export {variable} && {command}"
    )


def contract_command(product: Product) -> str:
    result = TARGET / product.dag_id / "contract_test.json"
    test = shlex.join(
        [
            "datacontract",
            "test",
            "--server",
            "trino",
            "--output",
            str(result),
            "--output-format",
            "json",
        ]
    )
    # The test runs on a copy whose server is this environment's Trino, the catalog of the
    # product's engine and the product's own gold schema, whatever the contract says.
    here = shlex.join(
        [
            "python",
            str(PLATFORM / "access" / "contract_here.py"),
            str(product.contract_path),
            product.spec.engine.catalog,
            product.schema("gold"),
        ]
    )
    return with_trino_token(
        "DATACONTRACT_TRINO_JWT_TOKEN", f'contract=$({here}) && {test} "$contract"'
    )


def publishing(product: Product, directory: Path, path: str, *files: str, after: str) -> str:
    """The command, then its artifacts to where the catalog sync reads them, also when the
    command failed: what failed is in them. The task fails if they cannot be left."""
    publish = shlex.join(
        [
            "python",
            str(PLATFORM / "access" / "publish_artifacts.py"),
            naming.ARTIFACTS_BUCKET,
            str(directory),
            f"{naming.artifacts_path(product.domain, product.name)}{path}",
            *files,
        ]
    )
    return f"{after}; status=$?; {publish} && exit $status"


def artifacts_key(product: Product) -> dict[str, str]:
    key = f"conn.artifacts_{product.domain}"
    return {
        "ARTIFACTS_KEY": f"{{{{ {key}.login }}}}",
        "ARTIFACTS_SECRET": f"{{{{ {key}.password }}}}",
        "ARTIFACTS_TOKEN": f"{{{{ {key}.extra_dejson.session_token }}}}",
    }


def asset(product: Product) -> Asset:
    return Asset(naming.asset_name(product.domain, product.name))


def build_dag(product: Product, upstream: list[Product]) -> DAG:
    with DAG(
        dag_id=product.dag_id,
        schedule=[asset(p) for p in upstream] or product.spec.schedule,
        start_date=datetime(2026, 1, 1),
        catchup=False,
        max_active_runs=1,
        default_args={"execution_timeout": TASK_TIMEOUT, "retry_delay": RETRY_DELAY},
        # People see and start only the DAGs of their own domain.
        access_control={
            f"domain-{product.domain}-owner": {
                "DAGs": {"can_read", "can_edit"},
                "DAG Runs": {"can_create"},
            },
            f"domain-{product.domain}-consumer": {"DAGs": {"can_read"}},
        },
        tags=[
            f"domain:{product.domain}",
            f"product:{product.name}",
            f"engine:{product.spec.engine.value}",
        ],
    ) as dag:
        # Each storage key reaches only the task that needs it, and only the landing zone
        # of the product's own domain: writing for ingestion, reading for bronze. Silver
        # and gold use the catalog's short-lived credentials. The build and the contract test
        # get a key that only writes the domain's part of the artifacts bucket.
        writer = f"conn.landing_{product.domain}_writer"
        reader = f"conn.landing_{product.domain}_reader"
        ingest = BashOperator(
            task_id="ingest",
            bash_command=ingest_command(product),
            # The source is on the internet; a build or a failed contract is not retried
            # by itself more than once, because the same input gives the same result.
            retries=2,
            env=task_env(
                S3_ACCESS_KEY=f"{{{{ {writer}.login }}}}",
                S3_SECRET_KEY=f"{{{{ {writer}.password }}}}",
                S3_SESSION_TOKEN=f"{{{{ {writer}.extra_dejson.session_token }}}}",
            ),
            append_env=False,
        )
        # The product's own engine builds all three layers, as the product's domain: the
        # catalog, or the warehouse for a product on Postgres, refuses writes outside it.
        engine = product.spec.engine
        if engine is Engine.POSTGRES:
            domain = f"conn.warehouse_{product.domain}"
            identity = {
                "WAREHOUSE_HOST": f"{{{{ {domain}.host }}}}",
                "WAREHOUSE_USER": f"{{{{ {domain}.login }}}}",
                "WAREHOUSE_PASSWORD": f"{{{{ {domain}.password }}}}",
            }
        else:
            domain = f"conn.domain_{product.domain}"
            identity = {
                "LAKE_CLIENT_ID": f"{{{{ {domain}.login }}}}",
                "LAKE_CLIENT_SECRET": f"{{{{ {domain}.password }}}}",
            }
        # DuckDB and Spark run inside the task and read the landing zone themselves, with the
        # read-only key of the product's domain, which only the bronze task receives. Trino
        # and Postgres are servers that read it with a key of their own.
        landing_key = (
            {
                "LANDING_READ_KEY": f"{{{{ {reader}.login }}}}",
                "LANDING_READ_SECRET": f"{{{{ {reader}.password }}}}",
                "LANDING_READ_TOKEN": f"{{{{ {reader}.extra_dejson.session_token }}}}",
            }
            if engine in (Engine.DUCKDB, Engine.SPARK)
            else {}
        )

        def dbt(layers: tuple[str, ...]) -> str:
            command = dbt_command(product, engine.value, layers)
            return with_trino_token("TRINO_TOKEN", command) if engine is Engine.TRINO else command

        dbt_bronze = BashOperator(
            task_id="dbt_bronze",
            bash_command=dbt(("bronze",)),
            retries=1,
            env=task_env(**identity, **landing_key),
            append_env=False,
        )
        # A table that was just built anew is a new table to the catalog, and a reader in
        # another domain gets it back in the next round of the access sync. Such a reader
        # waits for that round instead of failing on it.
        crosses_domains = any(p.domain != product.domain for p in upstream)
        dbt_build = BashOperator(
            task_id="dbt_build",
            bash_command=publishing(
                product,
                TARGET / product.dag_id / engine.value,
                f"/{engine.value}",
                "manifest.json",
                "run_results.json",
                after=dbt(("silver", "gold")),
            ),
            env=task_env(**identity, **artifacts_key(product)),
            append_env=False,
            retries=3 if crosses_domains else 1,
        )
        tester = f"conn.test_{product.domain}"
        contract_test = BashOperator(
            task_id="contract_test",
            bash_command=publishing(
                product,
                TARGET / product.dag_id,
                "",
                "contract_test.json",
                after=contract_command(product),
            ),
            # The domain's own test identity: it reads this domain's gold as the contract
            # describes it and can change nothing.
            env=task_env(
                LAKE_CLIENT_ID=f"{{{{ {tester}.login }}}}",
                LAKE_CLIENT_SECRET=f"{{{{ {tester}.password }}}}",
                DATACONTRACT_TRINO_AUTHENTICATION="jwt",
                REQUESTS_CA_BUNDLE=os.environ.get("TRINO_CA", ""),
                **artifacts_key(product),
            ),
            append_env=False,
            outlets=[asset(product)],
        )
        ingest >> dbt_bronze >> dbt_build >> contract_test
    return dag


def load_products() -> list[Product]:
    products = []
    for directory in product_directories(PLATFORM / "products"):
        try:
            products.append(load_product(directory))
        except Exception:
            # One broken definition must not take every other product's DAG down with it;
            # `vend validate` in CI is what keeps broken definitions out of main.
            log.exception("Skipping product in %s", directory)
    return products


products = load_products()
for product in products:
    missing = missing_upstream(product, products, PLATFORM / "dbt")
    if missing:
        # Without them it would run on its own schedule, or never, on data that is not there.
        log.error("No DAG for %s: it reads %s, which did not load", product.dag_id, missing)
        continue
    try:
        upstream = upstream_products(product, products, PLATFORM / "dbt")
        globals()[product.dag_id] = build_dag(product, upstream)
    except Exception:
        log.exception("No DAG for %s", product.dag_id)
