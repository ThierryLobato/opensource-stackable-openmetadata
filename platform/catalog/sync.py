"""Bring OpenMetadata up to date with the lake and with every product definition.

Three steps, all safe to repeat:
1. catalog the Iceberg tables through Trino;
2. per product, load its dbt artifacts for descriptions, lineage and test results;
3. per product, set team, domain and data product, and import its data contract.

Runs with the ingestion bot's token and reads Trino as the user `openmetadata`.
"""

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import boto3
import requests
import yaml
from metadata.workflow.metadata import MetadataWorkflow

from vend import engine_tree, idp, naming, semantic, superset
from vend.contract import CLASSIFICATIONS
from vend.dependencies import foreign_refs
from vend.product import Engine, Product, load_product, product_directories

PLATFORM = Path(os.environ.get("PLATFORM_DIR", "/opt/platform"))
TARGET = Path(os.environ.get("DBT_TARGET_DIR", PLATFORM / "dbt" / "target"))
SERVER = os.environ["OPENMETADATA_URL"].rstrip("/")
TOKEN = os.environ["OPENMETADATA_TOKEN"]
# A service is named after where the data is, not after what reads it: `lake` for the Iceberg
# tables every lake engine writes, `warehouse` for the products on Postgres. The name is also
# the catalog people read it in through Trino, and the database inside the service.
LAKE = Engine.DUCKDB.catalog
WAREHOUSE = Engine.POSTGRES.catalog
# A service was a store before it was an engine. Their tables go here; the empty services
# are removed by the bootstrap, which may do that.
FORMER_SERVICES = (LAKE, WAREHOUSE)
# Which engine builds the tables of which product, by the prefix of their names.
BUILDERS: dict[str, Engine] = {}


def table_address(schema: str, table: str) -> str:
    """Where the catalog keeps a table: under its engine, then under where it is stored."""
    engine = BUILDERS[table.split(naming.SEPARATOR, 1)[0]]
    return f"{engine.value}.{engine.catalog}.{schema}.{table}"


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


def trino_token() -> str:
    response = requests.post(
        os.environ["LAKE_TOKEN_URI"],
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["LAKE_CLIENT_ID"],
            "client_secret": os.environ["LAKE_CLIENT_SECRET"],
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def ingest_tables() -> None:
    """One database service per engine, each with the tables that engine builds.

    The service says who built a table, the database below it where the table is stored:
    `lake`, `warehouse` or `clickhouse`. The three lake engines are read through Trino, a
    table belonging to the engine of the product its name starts with.
    """
    built: dict[Engine, list[str]] = {}
    for product, engine in sorted(BUILDERS.items()):
        built.setdefault(engine, []).append(f"^{naming.model_name(product, '')}.*")
    schemas = {"schemaFilterPattern": {"includes": [LAYER_SCHEMAS]}}
    for engine, tables in built.items():
        if engine is Engine.POSTGRES:
            connection = {
                "type": "Postgres",
                "hostPort": f"{os.environ['WAREHOUSE_HOST']}:5432",
                # A role that sees which tables exist and can read none of them.
                "username": os.environ["WAREHOUSE_USER"],
                "authType": {"password": os.environ["WAREHOUSE_PASSWORD"]},
                "database": WAREHOUSE,
            }
        elif engine is Engine.CLICKHOUSE:
            connection = {
                "type": "Clickhouse",
                "hostPort": f"{os.environ['CLICKHOUSE_HOST']}:8123",
                # Like the role in the warehouse: it is shown the tables and reads none.
                "username": os.environ["CLICKHOUSE_USER"],
                "password": os.environ["CLICKHOUSE_PASSWORD"],
                # ClickHouse has no level above its databases; here it gets the engine's.
                "databaseName": engine.catalog,
            }
        else:
            connection = {
                "type": "Trino",
                "hostPort": f"{os.environ['TRINO_HOST']}:{os.environ['TRINO_PORT']}",
                # Must be the name in the token; any other name is impersonation.
                "username": f"service-account-{os.environ['LAKE_CLIENT_ID']}",
                "authType": {"jwt": trino_token()},
                "verify": os.environ["TRINO_CA"],
                "catalog": LAKE,
            }
        run_workflow(
            {
                "type": connection["type"].lower(),
                "serviceName": engine.value,
                "serviceConnection": {"config": connection},
                "sourceConfig": {
                    "config": {
                        "type": "DatabaseMetadata",
                        **schemas,
                        "tableFilterPattern": {
                            "includes": tables,
                            "excludes": [f".*{naming.BUILDING_MARK}.*"],
                        },
                    }
                },
            }
        )


def fetch_artifacts(products: list[Product]) -> None:
    """Bring what the runs left in the artifacts bucket to where the steps below read it."""
    store = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=os.environ["ARTIFACTS_KEY"],
        aws_secret_access_key=os.environ["ARTIFACTS_SECRET"],
        aws_session_token=os.environ["ARTIFACTS_TOKEN"],
    )
    for product in products:
        path = naming.artifacts_path(product.domain, product.name)
        found = store.list_objects_v2(Bucket=naming.ARTIFACTS_BUCKET, Prefix=f"{path}/")
        for item in found.get("Contents", []):
            file = TARGET / product.dag_id / item["Key"].removeprefix(f"{path}/")
            file.parent.mkdir(parents=True, exist_ok=True)
            store.download_file(naming.ARTIFACTS_BUCKET, item["Key"], str(file))


def ingest_dbt(product: Product) -> bool:
    """Load the artifacts of the product's last silver and gold build, if it has run."""
    upstream_models = foreign_refs(product, PLATFORM / "dbt")
    target = TARGET / product.dag_id / product.spec.engine.value
    manifest = target / "manifest.json"
    if not manifest.is_file():
        return False
    files = {"dbtManifestFilePath": str(manifest)}
    if (target / "run_results.json").is_file():
        files["dbtRunResultsFilePath"] = str(target / "run_results.json")
    run_workflow(
        {
            "type": "dbt",
            "serviceName": product.spec.engine.value,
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
        accept: tuple[int, ...] = (),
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
        if response.status_code in accept:
            return {}
        if not response.ok:
            raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:300]}")
        return response.json() if response.content else {}

    def put(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.call("PUT", path, json=body)

    def tables(self, engine: Engine, schema: str) -> list[dict[str, Any]]:
        fqn = f"{engine.value}.{engine.catalog}.{schema}"
        return self.call("GET", "/tables", params={"databaseSchema": fqn, "limit": 1000})["data"]


def built_table(api: Api, schema: str, name: str) -> dict[str, Any] | None:
    """The table, or None while its product has not built it yet.

    That it is a gold table of a contract was checked when the semantic model was read.
    """
    address = table_address(schema, name)
    table = api.call("GET", f"/tables/name/{address}", accept=(404,))
    if not table:
        print(f"{address} is not built yet: left out of the lineage")
    return table or None


def reference(entity: dict[str, Any], kind: str) -> dict[str, str]:
    return {"id": entity["id"], "type": kind}


CLASSIFICATION = "DataClassification"
ENGINE = "Engine"
ORCHESTRATOR = "airflow"
LANDING = "landing"
APPS = "streamlit"
BI = "superset"
SUPERSET_BROWSER_URL = os.environ.get("SUPERSET_BROWSER_URL", "http://localhost:8088")
SUPERSET_DASHBOARDS = PLATFORM / "superset" / "dashboards"
DASHBOARD_BROWSER_URL = os.environ.get("DASHBOARD_BROWSER_URL", "http://localhost:8501")
LANDING_BUCKET = os.environ.get("LANDING_BUCKET", "landing")
# Where a person opens Airflow; the sync itself never calls it.
AIRFLOW_BROWSER_URL = os.environ.get("AIRFLOW_BROWSER_URL", "http://localhost:8080")
# The tasks the DAG factory gives every product, in order.
PRODUCT_TASKS = {
    "ingest": "Fetches the source data into the landing zone.",
    "dbt_bronze": "dbt builds bronze on {engine}.",
    "dbt_build": "dbt builds silver and gold on {engine}.",
    "contract_test": "Checks the gold tables against the data contract.",
}


def team_name(domain: str, role: str) -> str:
    return f"domain-{domain}-{role}"


def mirror_identity_provider(api: Api) -> set[str]:
    """Make every domain of the identity provider a domain with teams; returns the domains."""
    groups = idp.group_members(
        os.environ.get("KEYCLOAK_URL", "http://keycloak:8080"),
        os.environ.get("KEYCLOAK_REALM", "platform"),
        os.environ["IDP_CLIENT_ID"],
        os.environ["IDP_CLIENT_SECRET"],
    )
    domains = idp.domains_in(list(groups))
    # A person exists in OpenMetadata from the first login on; until then the team
    # cannot hold them, and the next sync after that login adds them.
    known = {
        user["name"]: user["id"]
        for user in api.call("GET", "/users", params={"limit": 1000})["data"]
    }
    for domain in sorted(domains):
        teams = {
            role: api.put(
                "/teams",
                {
                    "name": team_name(domain, role),
                    "teamType": "Group",
                    "description": "Mirrors the identity provider group of the same name.",
                    "users": [
                        known[member]
                        for member in groups[team_name(domain, role)]
                        if member in known
                    ],
                },
            )
            for role in ("owner", "consumer")
            if team_name(domain, role) in groups
        }
        api.put(
            "/domains",
            {
                "name": domain,
                "domainType": "Source-aligned",
                "description": f"Domain {domain}.",
                "owners": [reference(teams["owner"], "team")],
            },
        )
    return domains


def ensure_tags(api: Api, classification: str, description: str, tags: dict[str, str]) -> None:
    api.put(
        "/classifications",
        {"name": classification, "description": description, "mutuallyExclusive": True},
    )
    for name, meaning in tags.items():
        tag = api.put(
            "/tags", {"classification": classification, "name": name, "description": meaning}
        )
        # A PUT by a bot leaves a description that is already there; a patch replaces it.
        if tag.get("description") != meaning:
            api.call(
                "PATCH",
                f"/tags/{tag['id']}",
                json=[{"op": "add", "path": "/description", "value": meaning}],
                content_type="application/json-patch+json",
            )


def ensure_classification_tags(api: Api) -> None:
    ensure_tags(
        api,
        CLASSIFICATION,
        "How sensitive a column is, as its data contract states.",
        {level: f"Classified {level} in the data contract." for level in CLASSIFICATIONS},
    )
    ensure_tags(
        api,
        ENGINE,
        "The engine that builds a product: on its tables and on its pipeline. The five are "
        "equals; each tag says what its engine is good at and where it stops.",
        {engine.value: engine_tree.describe(engine) for engine in Engine},
    )


STORES = {
    LAKE: "The lake: Iceberg tables on Parquet files, in one catalog.",
    WAREHOUSE: "The warehouse: tables in a Postgres database.",
    Engine.CLICKHOUSE.catalog: "ClickHouse: tables in its own column store.",
}
# OpenMetadata reads the lake through Trino, so the services of the lake engines carry that
# type. What built the tables is the name of the service.
READ_THROUGH = "OpenMetadata reads these tables through Trino, whatever built them."


def describe_engines(api: Api) -> None:
    """Say on each service what its engine is, and on its database where the tables are."""
    for engine in Engine:
        service = api.call("GET", f"/services/databaseServices/name/{engine.value}", accept=(404,))
        if not service:
            continue
        title = engine_tree.PROFILES[engine].title
        note = (
            ""
            if engine in (Engine.TRINO, Engine.POSTGRES, Engine.CLICKHOUSE)
            else f"\n\n{READ_THROUGH}"
        )
        texts = {
            f"/services/databaseServices/{service['id']}": (
                f"Every table dbt builds on {title}.\n\n{engine_tree.describe(engine)}{note}"
            )
        }
        database = api.call(
            "GET", f"/databases/name/{engine.value}.{engine.catalog}", accept=(404,)
        )
        if database:
            texts[f"/databases/{database['id']}"] = (
                f"{STORES[engine.catalog]} Here: the tables in it that {title} built."
            )
        for path, text in texts.items():
            api.call(
                "PATCH",
                path,
                json=[{"op": "add", "path": "/description", "value": text}],
                content_type="application/json-patch+json",
            )


def label(classification: str, name: str) -> dict[str, str]:
    return {
        "tagFQN": f"{classification}.{name}",
        "source": "Classification",
        "labelType": "Automated",
        "state": "Confirmed",
    }


def without(tags: list[dict[str, Any]], classification: str) -> list[dict[str, Any]]:
    return [tag for tag in tags if not tag["tagFQN"].startswith(f"{classification}.")]


def tag_columns(api: Api, table: dict[str, Any], classified: dict[str, str]) -> None:
    """Put the contract's classification on each column, replacing an earlier one."""
    columns = api.call("GET", f"/tables/{table['id']}", params={"fields": "columns,tags"})
    patch = []
    for index, column in enumerate(columns["columns"]):
        level = classified.get(column["name"])
        if level is None:
            continue
        kept = without(column.get("tags", []), CLASSIFICATION)
        tags = [*kept, label(CLASSIFICATION, level)]
        patch.append({"op": "add", "path": f"/columns/{index}/tags", "value": tags})
    if patch:
        api.call(
            "PATCH",
            f"/tables/{table['id']}",
            json=patch,
            content_type="application/json-patch+json",
        )


def attribute_lineage(api: Api, table: dict[str, Any], pipeline: dict[str, Any]) -> None:
    """Name the DAG on every edge into the table, keeping what dbt recorded on it."""
    lineage = api.call(
        "GET", f"/lineage/table/{table['id']}", params={"upstreamDepth": 1, "downstreamDepth": 0}
    )
    kinds = {node["id"]: node["type"] for node in lineage.get("nodes", [])}
    for edge in lineage.get("upstreamEdges", []):
        if edge["toEntity"] != table["id"] or kinds.get(edge["fromEntity"]) != "table":
            continue
        details = {
            key: value
            for key, value in edge.get("lineageDetails", {}).items()
            if key in ("sqlQuery", "columnsLineage", "source", "description")
        }
        api.put(
            "/lineage",
            {
                "edge": {
                    "fromEntity": {"id": edge["fromEntity"], "type": "table"},
                    "toEntity": {"id": table["id"], "type": "table"},
                    "lineageDetails": {**details, "pipeline": reference(pipeline, "pipeline")},
                }
            },
        )


def tally(checks: list[dict[str, Any]]) -> dict[str, int]:
    passed = sum(check["result"] == "passed" for check in checks)
    return {"passed": passed, "failed": len(checks) - passed, "total": len(checks)}


def contract_outcome(product: Product) -> dict[str, Any] | None:
    """What the product's last contract test found; OpenMetadata cannot run it itself."""
    file = TARGET / product.dag_id / "contract_test.json"
    if not file.exists():
        return None
    run = json.loads(file.read_text())
    checks = run["checks"]
    failed = [check["name"] for check in checks if check["result"] != "passed"]
    ended = datetime.fromisoformat(run["timestampEnd"])
    return {
        "timestamp": int(ended.timestamp() * 1000),
        "contractExecutionStatus": "Success" if run["result"] == "passed" else "Failed",
        "result": (
            f"datacontract test in DAG {product.dag_id}: "
            + ("; ".join(failed) if failed else f"all {len(checks)} checks passed")
        ),
        "schemaValidation": tally([c for c in checks if c["category"] == "schema"]),
        "qualityValidation": tally([c for c in checks if c["category"] != "schema"]),
    }


def landing_containers(
    api: Api, product: Product, owners: list[dict[str, str]]
) -> dict[str, dict[str, Any]]:
    """The folders the ingest task fills, one per resource, under one for the product."""
    source = product.spec.source
    common = {"service": LANDING, "domains": [product.domain], "owners": owners}
    landing = naming.landing_path(product.domain, product.name)
    folder = api.put(
        "/containers",
        {
            **common,
            "name": product.name,
            "description": f"What the ingest task of {product.dag_id} fetched.",
            "fullPath": f"s3://{LANDING_BUCKET}/{landing}",
        },
    )
    return {
        resource: api.put(
            "/containers",
            {
                **common,
                "name": resource,
                "parent": reference(folder, "container"),
                "description": f"Parquet files of {source.base_url}/{resource}, one per run.",
                "fullPath": f"s3://{LANDING_BUCKET}/{landing}/{resource}",
                "fileFormats": ["parquet"],
            },
        )
        for resource in source.resources
    }


def publish_app(api: Api, definition: Path, products: list[Product]) -> int:
    """Show an app as a dashboard that reads the gold tables its definition names."""
    app = yaml.safe_load(definition.read_text())
    team = api.call("GET", f"/teams/name/{team_name(app['domain'], 'owner')}")
    dashboard = api.put(
        "/dashboards",
        {
            "name": definition.parent.name,
            "displayName": app["title"],
            "description": app["description"],
            "service": APPS,
            "sourceUrl": DASHBOARD_BROWSER_URL,
            "domains": [app["domain"]],
            "owners": [reference(team, "team")],
        },
    )
    by_path = {f"{product.domain}/{product.name}": product for product in products}
    edges = 0
    for path in app["reads"]:
        product = by_path[path]
        names = {obj.table for obj in product.contract.objects}
        for table in api.tables(product.spec.engine, product.schema("gold")):
            if table["name"] in names:
                api.put(
                    "/lineage",
                    {
                        "edge": {
                            "fromEntity": reference(table, "table"),
                            "toEntity": reference(dashboard, "dashboard"),
                        }
                    },
                )
                edges += 1
    return edges


def publish_dashboard(api: Api, dashboard: superset.Dashboard) -> int:
    """Show a Superset dashboard at the end of the lineage: table, metric, dashboard."""
    body = {
        "name": dashboard.slug,
        "displayName": dashboard.title,
        "description": dashboard.description,
        "service": BI,
        "sourceUrl": f"{SUPERSET_BROWSER_URL}/superset/dashboard/{dashboard.slug}/",
    }
    domains = {schema.removesuffix("__gold") for _, schema, _ in dashboard.tables}
    if len(domains) == 1:
        [domain] = domains
        team = api.call("GET", f"/teams/name/{team_name(domain, 'owner')}")
        body |= {"domains": [domain], "owners": [reference(team, "team")]}
    entity = api.put("/dashboards", body)
    sources = [
        reference(table, "table")
        for _, schema, name in dashboard.tables
        if (table := built_table(api, schema, name))
    ] + [
        reference(api.call("GET", f"/metrics/name/{name}"), "metric") for name in dashboard.metrics
    ]
    for source in sources:
        api.put(
            "/lineage",
            {"edge": {"fromEntity": source, "toEntity": reference(entity, "dashboard")}},
        )
    return len(sources)


def publish_metrics(api: Api, product: Product) -> set[str]:
    """Show the metrics of the product's semantic model, each computed from its table."""
    found = semantic.metrics(product)
    if not found:
        return set()
    team = api.call("GET", f"/teams/name/{team_name(product.domain, 'owner')}")
    for metric in found:
        entity = api.put(
            "/metrics",
            {
                "name": metric.name,
                "description": metric.description or "",
                "metricExpression": {"language": "SQL", "code": metric.expression},
                "domains": [product.domain],
                "owners": [reference(team, "team")],
            },
        )
        if metric.table is None:
            continue
        _, schema, name = metric.table.split(".")
        table = built_table(api, schema, name)
        if table is None:
            continue
        api.put(
            "/lineage",
            {
                "edge": {
                    "fromEntity": reference(table, "table"),
                    "toEntity": reference(entity, "metric"),
                }
            },
        )
    return {metric.name for metric in found}


def remove_other_metrics(api: Api, defined: set[str]) -> list[str]:
    """Remove every metric no model defines: a metric has one definition, in a product."""
    removed = []
    for metric in api.call("GET", "/metrics", params={"limit": 1000})["data"]:
        if metric["name"] not in defined:
            api.call("DELETE", f"/metrics/{metric['id']}", params={"hardDelete": "true"})
            removed.append(metric["name"])
    return sorted(removed)


def govern(api: Api, product: Product) -> int:
    """Set owner, domain, data product and contract; returns the number of tables found."""
    prefix = naming.model_name(product.name, "")
    tables = {
        table["name"]: table
        for layer in naming.LAYERS
        for table in api.tables(product.spec.engine, product.schema(layer))
        if table["name"].startswith(prefix)
    }
    if not tables:
        return 0
    # The owner is the owner group of the domain, as the identity provider has it.
    team = api.call("GET", f"/teams/name/{team_name(product.domain, 'owner')}")
    owners = [reference(team, "team")]
    assets = [reference(table, "table") for table in tables.values()]
    api.put(f"/domains/{product.domain}/assets/add", {"assets": assets})
    engine = label(ENGINE, product.spec.engine.value)
    for table in tables.values():
        current = api.call("GET", f"/tables/{table['id']}", params={"fields": "tags"})
        api.call(
            "PATCH",
            f"/tables/{table['id']}",
            json=[
                {"op": "add", "path": "/owners", "value": owners},
                {
                    "op": "add",
                    "path": "/tags",
                    "value": [*without(current.get("tags", []), ENGINE), engine],
                },
            ],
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
    pipeline = api.put(
        "/pipelines",
        {
            "name": product.dag_id,
            "displayName": product.dag_id,
            "description": f"Builds data product {product.name} on {product.spec.engine.value}.",
            "service": ORCHESTRATOR,
            "sourceUrl": f"{AIRFLOW_BROWSER_URL}/dags/{product.dag_id}",
            "tasks": [
                {
                    "name": task,
                    "description": PRODUCT_TASKS[task].format(engine=product.spec.engine.value),
                    "downstreamTasks": list(PRODUCT_TASKS)[index + 1 : index + 2],
                }
                for index, task in enumerate(PRODUCT_TASKS)
            ],
            "domains": [product.domain],
            "owners": owners,
        },
    )
    built = api.call("GET", f"/pipelines/{pipeline['id']}", params={"fields": "tags"})
    api.call(
        "PATCH",
        f"/pipelines/{pipeline['id']}",
        json=[
            {
                "op": "add",
                "path": "/tags",
                "value": [*without(built.get("tags", []), ENGINE), engine],
            }
        ],
        content_type="application/json-patch+json",
    )
    api.put(f"/dataProducts/{name}/assets/add", {"assets": [reference(pipeline, "pipeline")]})
    for table in tables.values():
        attribute_lineage(api, table, pipeline)
    for resource, container in landing_containers(api, product, owners).items():
        bronze = tables.get(naming.model_name(product.name, f"raw_{resource}"))
        if bronze:
            api.put(
                "/lineage",
                {
                    "edge": {
                        "fromEntity": reference(container, "container"),
                        "toEntity": reference(bronze, "table"),
                        "lineageDetails": {
                            "pipeline": reference(pipeline, "pipeline"),
                            "source": "PipelineLineage",
                        },
                    }
                },
            )
    contract_tables = [tables[o.table] for o in product.contract.objects if o.table in tables]
    api.put(
        f"/dataProducts/{name}/outputPorts/add",
        {"assets": [reference(table, "table") for table in contract_tables]},
    )
    outcome = contract_outcome(product)
    levels = [c.classification for o in product.contract.objects for c in o.properties]
    strictest = max(filter(None, levels), key=CLASSIFICATIONS.index, default=None)
    for table in contract_tables:
        contract = api.call(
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
        patch: list[dict[str, Any]] = [{"op": "add", "path": "/owners", "value": owners}]
        if strictest:
            patch.append(
                {"op": "add", "path": "/security", "value": {"dataClassification": strictest}}
            )
        api.call(
            "PATCH",
            f"/dataContracts/{contract['id']}",
            json=patch,
            content_type="application/json-patch+json",
        )
        recorded = api.call("GET", f"/dataContracts/{contract['id']}").get("latestResult", {})
        if outcome and recorded.get("timestamp") != outcome["timestamp"]:
            # 409: this outcome is already recorded, which the latest result does not
            # always show.
            api.call(
                "PUT",
                f"/dataContracts/{contract['id']}/results",
                json={"dataContractFQN": contract["fullyQualifiedName"], **outcome},
                accept=(409,),
            )
    for obj in product.contract.objects:
        if obj.table in tables:
            classified = {c.name: c.classification for c in obj.properties if c.classification}
            tag_columns(api, tables[obj.table], classified)
    return len(tables)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    products = []
    for directory in product_directories(PLATFORM / "products"):
        try:
            products.append(load_product(directory))
        except Exception:
            log.exception("Skipping product in %s", directory)

    api = Api()
    BUILDERS.update({product.name: product.spec.engine for product in products})
    for former in FORMER_SERVICES:
        api.call(
            "DELETE",
            f"/databases/name/{former}.{former}",
            params={"hardDelete": "true", "recursive": "true"},
            accept=(404,),
        )
    fetch_artifacts(products)
    ingest_tables()
    print("cataloged the tables of every engine")
    domains = mirror_identity_provider(api)
    ensure_classification_tags(api)
    describe_engines(api)
    api.put(
        "/services/pipelineServices",
        {
            "name": ORCHESTRATOR,
            "serviceType": "Airflow",
            "description": "Runs every data product; one DAG per product.",
        },
    )
    api.put(
        "/services/storageServices",
        {
            "name": LANDING,
            "serviceType": "S3",
            "description": "The landing zone: raw files as the ingest tasks fetched them.",
        },
    )
    api.put(
        "/services/dashboardServices",
        {
            "name": APPS,
            "serviceType": "CustomDashboard",
            "description": "Streamlit apps that read gold tables as the person looking.",
        },
    )
    api.put(
        "/services/dashboardServices",
        {
            "name": BI,
            "serviceType": "Superset",
            "description": "Dashboards on the metrics the products define.",
        },
    )
    print(f"mirrored domains {', '.join(sorted(domains))} from the identity provider")
    failed = False
    metrics: set[str] = set()
    for product in products:
        try:
            if product.domain not in domains:
                raise RuntimeError(f"domain {product.domain} is not in the identity provider")
            has_dbt = ingest_dbt(product)
            count = govern(api, product)
            metrics |= publish_metrics(api, product)
        except Exception:
            log.exception("%s failed", product.dag_id)
            failed = True
            continue
        # Printed, because the ingestion library takes over the logging configuration.
        print(
            f"{product.dag_id}: {count} tables, dbt artifacts {'loaded' if has_dbt else 'absent'}"
        )
    # Not after a failure: a product that failed would lose the metrics it still defines.
    if not failed:
        removed = remove_other_metrics(api, metrics)
        print(f"metrics: {len(metrics)} defined, removed {', '.join(removed) or 'none'}")
    for definition in sorted((PLATFORM / "apps").glob("*/app.yml")):
        try:
            edges = publish_app(api, definition, products)
        except Exception:
            log.exception("app %s failed", definition.parent.name)
            failed = True
            continue
        print(f"app {definition.parent.name}: reads {edges} tables")
    try:
        boards = superset.dashboards(SUPERSET_DASHBOARDS, products)
    except Exception:
        log.exception("the superset dashboards cannot be read")
        return 1
    for board in boards:
        try:
            edges = publish_dashboard(api, board)
        except Exception:
            log.exception("dashboard %s failed", board.slug)
            failed = True
            continue
        print(f"dashboard {board.slug}: built on {edges} tables and metrics")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
