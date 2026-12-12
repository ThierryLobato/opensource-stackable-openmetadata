"""One DAG per data product, derived from products/<domain>/<product>/product.yml.

Each DAG has the same four tasks: land the source data, load it into bronze with
DuckDB, build silver and gold with dbt on the product's engine, and check the
result against its contract.
"""

import logging
import os
import shlex
from datetime import datetime
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

from vend.product import Engine, Product, load_product, product_directories

PLATFORM = Path(os.environ.get("PLATFORM_DIR", "/opt/platform"))
PYTHON = "/opt/platform-venv/bin/python"

log = logging.getLogger(__name__)


def ingest_command(product: Product) -> str:
    source = product.spec.source
    args = [
        PYTHON,
        str(PLATFORM / "ingestion" / "rest_api_to_landing.py"),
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
            "--project-dir",
            str(dbt),
            "--target-path",
            str(dbt / "target" / product.dag_id / target),
        ]
    )


def contract_command(product: Product) -> str:
    return shlex.join(["datacontract", "test", str(product.contract_path), "--server", "trino"])


def build_dag(product: Product) -> DAG:
    with DAG(
        dag_id=product.dag_id,
        schedule=product.spec.schedule,
        start_date=datetime(2026, 1, 1),
        catchup=False,
        max_active_runs=1,
        tags=[
            f"domain:{product.domain}",
            f"product:{product.name}",
            f"engine:{product.spec.engine.value}",
        ],
    ) as dag:
        ingest = BashOperator(task_id="ingest", bash_command=ingest_command(product))
        # Bronze reads the Parquet landing zone, which only DuckDB does well without a
        # cluster, so it is the same for every product; the product's engine starts at silver.
        dbt_bronze = BashOperator(
            task_id="dbt_bronze",
            bash_command=dbt_command(product, Engine.DUCKDB.value, ("bronze",)),
        )
        dbt_build = BashOperator(
            task_id="dbt_build",
            bash_command=dbt_command(product, product.spec.engine.value, ("silver", "gold")),
        )
        contract_test = BashOperator(
            task_id="contract_test",
            bash_command=contract_command(product),
            env={"DATACONTRACT_TRINO_USERNAME": "airflow", "DATACONTRACT_TRINO_PASSWORD": ""},
            append_env=True,
        )
        ingest >> dbt_bronze >> dbt_build >> contract_test
    return dag


for directory in product_directories(PLATFORM / "products"):
    try:
        product = load_product(directory)
    except Exception:
        # One broken definition must not take every other product's DAG down with it;
        # `vend validate` in CI is what keeps broken definitions out of main.
        log.exception("Skipping product in %s", directory)
        continue
    globals()[product.dag_id] = build_dag(product)
