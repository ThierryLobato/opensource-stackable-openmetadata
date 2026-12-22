"""One DAG per data product, derived from products/<domain>/<product>/product.yml.

Each DAG has the same four tasks: land the source data, build bronze and then silver and
gold with dbt on the product's engine, and check the result against its contract.

What a product brings is code, so on Kubernetes each task runs in a pod of its own that
has nothing of Airflow and only the Secrets it needs; the task in Airflow starts that pod
and follows it. On compose it runs next to Airflow, for local development only.

A product that reads another product's tables has no schedule of its own: it starts
once every product it reads has finished a run that passed its contract test.
"""

import logging
import os
import shlex
from datetime import datetime, timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset, BaseOperator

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

# The pod a task of a product runs in on Kubernetes; without it a task runs where Airflow
# does. The template says where things are and what the pod may do on the cluster.
POD_TEMPLATE = os.environ.get("PRODUCT_TASK_TEMPLATE")
# The group that may read the certificate in the pod. OpenShift picks it itself.
POD_GROUP = os.environ.get("PRODUCT_TASK_FS_GROUP")
POD_START_SECONDS = 300
# What a field of a connection is called in the Secret of the same identity. A field that
# is not here is no secret: the template says it.
SECRET_KEYS = {
    "login": "clientId",
    "password": "clientSecret",  # pragma: allowlist secret
    "extra_dejson.session_token": "session_token",
}
# Variable to the connection and the field of it that fill it.
Keys = dict[str, tuple[str, str]]

log = logging.getLogger(__name__)


def task_env(**own: str) -> dict[str, str]:
    return {name: os.environ[name] for name in INHERITED if name in os.environ} | own


def product_task(
    product: Product,
    task_id: str,
    command: str,
    keys: Keys,
    settings: dict[str, str] | None = None,
    internet: bool = False,
    **options: object,
) -> BaseOperator:
    """A task that runs a product's command with these keys and nothing else that is secret."""
    if POD_TEMPLATE:
        return pod_task(product, task_id, command, keys, settings or {}, internet, **options)
    filled = {name: f"{{{{ conn.{of}.{field} }}}}" for name, (of, field) in keys.items()}
    return BashOperator(
        task_id=task_id,
        bash_command=command,
        env=task_env(**filled, **(settings or {})),
        append_env=False,
        **options,
    )


def pod_task(
    product: Product,
    task_id: str,
    command: str,
    keys: Keys,
    settings: dict[str, str],
    internet: bool,
    **options: object,
) -> BaseOperator:
    from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
    from airflow.providers.cncf.kubernetes.secret import Secret

    # The network policies go by these: only who loads a source reaches the internet, only
    # who builds in the warehouse reaches Postgres.
    reach = {"internet": internet, "warehouse": "WAREHOUSE_USER" in keys}
    return KubernetesPodOperator(
        task_id=task_id,
        name=f"{product.dag_id}-{task_id}".replace("_", "-"),
        pod_template_file=POD_TEMPLATE,
        cmds=["bash", "-c"],
        arguments=[command],
        env_vars=settings,
        secrets=[
            Secret("env", name, naming.identity_secret(of), SECRET_KEYS[field])
            for name, (of, field) in keys.items()
            if field in SECRET_KEYS
        ],
        labels={
            "domain": product.domain,
            "engine": product.spec.engine.value,
            **{f"egress.platform/{to}": "true" for to, needed in reach.items() if needed},
        },
        security_context={
            "runAsNonRoot": True,
            "seccompProfile": {"type": "RuntimeDefault"},
            **({"fsGroup": int(POD_GROUP)} if POD_GROUP else {}),
        },
        startup_timeout_seconds=POD_START_SECONDS,
        # The pod of a failed task stays, so it can be looked at.
        on_finish_action="delete_succeeded_pod",
        **options,
    )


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
    # In a pod of its own nothing has made the directory yet.
    ready = shlex.join(["mkdir", "-p", str(result.parent)])
    return with_trino_token(
        "DATACONTRACT_TRINO_JWT_TOKEN", f'{ready} && contract=$({here}) && {test} "$contract"'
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


def storage_key(prefix: str, connection: str) -> Keys:
    return {
        f"{prefix}_KEY": (connection, "login"),
        f"{prefix}_SECRET": (connection, "password"),
        f"{prefix}_TOKEN": (connection, "extra_dejson.session_token"),
    }


def lake_identity(connection: str) -> Keys:
    return {
        "LAKE_CLIENT_ID": (connection, "login"),
        "LAKE_CLIENT_SECRET": (connection, "password"),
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
        ingest = product_task(
            product,
            "ingest",
            ingest_command(product),
            {
                "S3_ACCESS_KEY": (f"landing_{product.domain}_writer", "login"),
                "S3_SECRET_KEY": (f"landing_{product.domain}_writer", "password"),
                "S3_SESSION_TOKEN": (
                    f"landing_{product.domain}_writer",
                    "extra_dejson.session_token",
                ),
            },
            internet=True,
            # The source is on the internet; a build or a failed contract is not retried
            # by itself more than once, because the same input gives the same result.
            retries=2,
        )
        # The product's own engine builds all three layers, as the product's domain: the
        # catalog, or the warehouse for a product on Postgres, refuses writes outside it.
        engine = product.spec.engine
        if engine is Engine.POSTGRES:
            role = f"warehouse_{product.domain}"
            identity: Keys = {
                "WAREHOUSE_HOST": (role, "host"),
                "WAREHOUSE_USER": (role, "login"),
                "WAREHOUSE_PASSWORD": (role, "password"),
            }
        else:
            identity = lake_identity(f"domain_{product.domain}")
        # DuckDB and Spark run inside the task and read the landing zone themselves, with the
        # read-only key of the product's domain, which only the bronze task receives. Trino
        # and Postgres are servers that read it with a key of their own.
        landing_key = (
            storage_key("LANDING_READ", f"landing_{product.domain}_reader")
            if engine in (Engine.DUCKDB, Engine.SPARK)
            else {}
        )
        artifacts_key = storage_key("ARTIFACTS", f"artifacts_{product.domain}")

        def dbt(layers: tuple[str, ...]) -> str:
            command = dbt_command(product, engine.value, layers)
            return with_trino_token("TRINO_TOKEN", command) if engine is Engine.TRINO else command

        dbt_bronze = product_task(
            product, "dbt_bronze", dbt(("bronze",)), identity | landing_key, retries=1
        )
        # A table that was just built anew is a new table to the catalog, and a reader in
        # another domain gets it back in the next round of the access sync. Such a reader
        # waits for that round instead of failing on it.
        crosses_domains = any(p.domain != product.domain for p in upstream)
        dbt_build = product_task(
            product,
            "dbt_build",
            publishing(
                product,
                TARGET / product.dag_id / engine.value,
                f"/{engine.value}",
                "manifest.json",
                "run_results.json",
                after=dbt(("silver", "gold")),
            ),
            identity | artifacts_key,
            retries=3 if crosses_domains else 1,
        )
        contract_test = product_task(
            product,
            "contract_test",
            publishing(
                product,
                TARGET / product.dag_id,
                "",
                "contract_test.json",
                after=contract_command(product),
            ),
            # The domain's own test identity: it reads this domain's gold as the contract
            # describes it and can change nothing.
            lake_identity(f"test_{product.domain}") | artifacts_key,
            {
                "DATACONTRACT_TRINO_AUTHENTICATION": "jwt",
                "REQUESTS_CA_BUNDLE": os.environ.get("TRINO_CA", ""),
            },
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
