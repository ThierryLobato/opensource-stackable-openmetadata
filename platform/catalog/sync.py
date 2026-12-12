"""Bring OpenMetadata up to date with the lake and with every product definition.

Three steps, all safe to repeat:
1. catalog the Iceberg tables through Trino;
2. per product, load its dbt artifacts for descriptions, lineage and test results;
3. per product, set team, domain and data product, and import its data contract.

Runs with the ingestion bot's token and reads Trino as the user `openmetadata`.
"""

import logging
import os
import sys
from pathlib import Path
from typing import Any

import requests
from metadata.workflow.metadata import MetadataWorkflow

from vend import naming
from vend.dependencies import foreign_refs
from vend.product import Product, load_product, product_directories

PLATFORM = Path(os.environ.get("PLATFORM_DIR", "/opt/platform"))
SERVER = os.environ["OPENMETADATA_URL"].rstrip("/")
TOKEN = os.environ["OPENMETADATA_TOKEN"]
SERVICE = "trino"
CATALOG = "lake"
LAYER_SCHEMAS = rf".*{naming.SEPARATOR}({'|'.join(naming.LAYERS)})$"

log = logging.getLogger("catalog-sync")


def workflow_config() -> dict[str, Any]:
    return {
        "loggerLevel": "WARN",
        "openMetadataServerConfig": {
            "hostPort": f"{SERVER}/api",
            "authProvider": "openmetadata",
            "securityConfig": {"jwtToken": TOKEN},
        },
    }


def run_workflow(source: dict[str, Any]) -> None:
    workflow = MetadataWorkflow.create(
        {
            "source": source,
            "sink": {"type": "metadata-rest", "config": {}},
            "workflowConfig": workflow_config(),
        }
    )
    workflow.execute()
    workflow.raise_from_status()
    workflow.stop()


def ingest_tables() -> None:
    run_workflow(
        {
            "type": "trino",
            "serviceName": SERVICE,
            "serviceConnection": {
                "config": {
                    "type": "Trino",
                    "hostPort": f"{os.environ['TRINO_HOST']}:{os.environ['TRINO_PORT']}",
                    "username": "openmetadata",
                    "catalog": CATALOG,
                }
            },
            "sourceConfig": {
                "config": {
                    "type": "DatabaseMetadata",
                    "schemaFilterPattern": {"includes": [LAYER_SCHEMAS]},
                }
            },
        }
    )


def ingest_dbt(product: Product) -> bool:
    """Load the artifacts of the product's last silver and gold build, if it has run."""
    upstream_models = foreign_refs(product, PLATFORM / "dbt")
    target = PLATFORM / "dbt" / "target" / product.dag_id / product.spec.engine.value
    manifest = target / "manifest.json"
    if not manifest.is_file():
        return False
    files = {"dbtManifestFilePath": str(manifest)}
    if (target / "run_results.json").is_file():
        files["dbtRunResultsFilePath"] = str(target / "run_results.json")
    run_workflow(
        {
            "type": "dbt",
            "serviceName": SERVICE,
            "sourceConfig": {
                "config": {
                    "type": "DBT",
                    "dbtConfigSource": {"dbtConfigType": "local", **files},
                    # The manifest holds every model of the project; keep to this product's,
                    # plus the models of other products it reads, so that lineage crosses over.
                    "tableFilterPattern": {
                        "includes": [
                            f"^{naming.model_name(product.name, '')}.*",
                            *(f"^{model}$" for model in sorted(upstream_models)),
                        ]
                    },
                    # Spark has no catalog level, so its manifest carries no database name.
                    "searchAcrossDatabases": True,
                }
            },
        }
    )
    return True


class Api:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {TOKEN}"

    def call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        json: object = None,
        data: bytes | None = None,
        content_type: str = "application/json",
    ) -> dict[str, Any]:
        response = self.session.request(
            method,
            f"{SERVER}/api/v1{path}",
            params=params,
            json=json,
            data=data,
            headers={"Content-Type": content_type},
            timeout=60,
        )
        if not response.ok:
            raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:300]}")
        return response.json() if response.content else {}

    def put(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.call("PUT", path, json=body)

    def tables(self, schema: str) -> list[dict[str, Any]]:
        fqn = f"{SERVICE}.{CATALOG}.{schema}"
        return self.call("GET", "/tables", params={"databaseSchema": fqn, "limit": 1000})["data"]


def reference(entity: dict[str, Any], kind: str) -> dict[str, str]:
    return {"id": entity["id"], "type": kind}


def govern(api: Api, product: Product) -> int:
    """Set owner, domain, data product and contract; returns the number of tables found."""
    prefix = naming.model_name(product.name, "")
    tables = {
        table["name"]: table
        for layer in naming.LAYERS
        for table in api.tables(product.schema(layer))
        if table["name"].startswith(prefix)
    }
    if not tables:
        return 0
    team_name = product.contract.model_extra.get("team", {}).get("name", product.domain)
    team = api.put("/teams", {"name": team_name, "teamType": "Group"})
    owners = [reference(team, "team")]
    api.put(
        "/domains",
        {
            "name": product.domain,
            "domainType": "Source-aligned",
            "description": f"Domain {product.domain}.",
            "owners": owners,
        },
    )
    assets = [reference(table, "table") for table in tables.values()]
    api.put(f"/domains/{product.domain}/assets/add", {"assets": assets})
    for table in tables.values():
        api.call(
            "PATCH",
            f"/tables/{table['id']}",
            json=[{"op": "add", "path": "/owners", "value": owners}],
            content_type="application/json-patch+json",
        )

    purpose = product.contract.model_extra.get("description", {}).get("purpose", "")
    data_product = api.put(
        "/dataProducts",
        {
            "name": product.dag_id,
            "displayName": product.name,
            "description": purpose or f"Data product {product.name}.",
            "domains": [product.domain],
            "owners": owners,
        },
    )
    name = data_product["fullyQualifiedName"]
    # Output ports must already be assets of the product, and creation ignores `assets`.
    api.put(f"/dataProducts/{name}/assets/add", {"assets": assets})
    contract_tables = [tables[o.table] for o in product.contract.objects if o.table in tables]
    api.put(
        f"/dataProducts/{name}/outputPorts/add",
        {"assets": [reference(table, "table") for table in contract_tables]},
    )
    for table in contract_tables:
        api.call(
            "PUT",
            "/dataContracts/odcs/yaml",
            params={
                "entityId": table["id"],
                "entityType": "table",
                "objectName": table["name"],
                "createTestCases": "true",
            },
            data=product.contract_path.read_bytes(),
            content_type="application/yaml",
        )
    return len(tables)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    products = []
    for directory in product_directories(PLATFORM / "products"):
        try:
            products.append(load_product(directory))
        except Exception:
            log.exception("Skipping product in %s", directory)

    ingest_tables()
    print("cataloged tables from Trino")
    api = Api()
    failed = False
    for product in products:
        try:
            has_dbt = ingest_dbt(product)
            count = govern(api, product)
        except Exception:
            log.exception("%s failed", product.dag_id)
            failed = True
            continue
        # Printed, because the ingestion library takes over the logging configuration.
        print(
            f"{product.dag_id}: {count} tables, dbt artifacts {'loaded' if has_dbt else 'absent'}"
        )
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
