"""Keep OpenMetadata in step with the lake: runs after any product has finished.

Only defined when the `catalog` profile is switched on. The task gets the ingestion
bot's token from the Airflow connection `openmetadata`; no other task receives it.
"""

import os
from datetime import datetime
from functools import reduce
from operator import or_
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset

from vend import naming
from vend.product import load_valid_products

PLATFORM = Path(os.environ.get("PLATFORM_DIR", "/opt/platform"))
ENABLED = "catalog" in os.environ.get("COMPOSE_PROFILES", "").split(",")
# What the sync takes from where it runs, by name: the task gets these and what is listed
# with it below, and nothing else the worker holds.
INHERITED = (
    "PATH",
    "HOME",
    "LANG",
    "TZ",
    "PYTHONPATH",
    "PLATFORM_DIR",
    "DBT_TARGET_DIR",
    "OPENMETADATA_URL",
    "KEYCLOAK_URL",
    "KEYCLOAK_REALM",
    "LAKE_TOKEN_URI",
    "TRINO_HOST",
    "TRINO_PORT",
    "TRINO_CA",
    "S3_ENDPOINT",
    "S3_REGION",
    "LANDING_BUCKET",
    "AIRFLOW_BROWSER_URL",
    "DASHBOARD_BROWSER_URL",
    "SUPERSET_BROWSER_URL",
)

if ENABLED:
    assets = [
        Asset(naming.asset_name(product.domain, product.name))
        for product in load_valid_products(PLATFORM / "products")
    ]
    with DAG(
        dag_id="catalog_sync",
        schedule=reduce(or_, assets) if assets else None,
        start_date=datetime(2026, 1, 1),
        catchup=False,
        max_active_runs=1,
        tags=["platform"],
    ):
        BashOperator(
            task_id="sync_openmetadata",
            bash_command="/opt/catalog-venv/bin/python /opt/platform/catalog/sync.py",
            env={name: os.environ[name] for name in INHERITED if name in os.environ}
            | {
                "OPENMETADATA_TOKEN": "{{ conn.openmetadata.password }}",
                "LAKE_CLIENT_ID": "{{ conn.trino_openmetadata.login }}",
                "LAKE_CLIENT_SECRET": "{{ conn.trino_openmetadata.password }}",
                "WAREHOUSE_HOST": "{{ conn.catalog_warehouse.host }}",
                "WAREHOUSE_USER": "{{ conn.catalog_warehouse.login }}",
                "WAREHOUSE_PASSWORD": "{{ conn.catalog_warehouse.password }}",
                "CLICKHOUSE_HOST": "{{ conn.catalog_clickhouse.host }}",
                "CLICKHOUSE_USER": "{{ conn.catalog_clickhouse.login }}",
                "CLICKHOUSE_PASSWORD": "{{ conn.catalog_clickhouse.password }}",
                "IDP_CLIENT_ID": "{{ conn.idp_reader.login }}",
                "IDP_CLIENT_SECRET": "{{ conn.idp_reader.password }}",
                "ARTIFACTS_KEY": "{{ conn.artifacts_reader.login }}",
                "ARTIFACTS_SECRET": "{{ conn.artifacts_reader.password }}",
                "ARTIFACTS_TOKEN": "{{ conn.artifacts_reader.extra_dejson.session_token }}",
            },
            append_env=False,
        )
