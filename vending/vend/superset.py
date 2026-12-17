"""What Superset shows of the products: one dataset per gold table that has a meaning.

The dataset's columns come from the contract and its metrics from the semantic model,
so nobody defines a metric in Superset by hand. The result is Superset's own import
format; Superset never has to ask Trino what a table looks like.
"""

import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

from vend import semantic
from vend.contract import ContractObject
from vend.product import Product

DATABASE = "Trino"
TIME_TYPES = ("date", "timestamp")
_NAMESPACE = uuid.UUID("5b1f0c1e-7c0a-4c58-9d2f-0c7f3a9f4e11")


def identifier(*parts: str) -> str:
    """The same identifier on every run, so an import updates instead of adds."""
    return str(uuid.uuid5(_NAMESPACE, "/".join(parts)))


def _document(content: dict) -> str:
    return yaml.safe_dump(content, sort_keys=False)


def database(uri: str, certificate: str) -> dict:
    return {
        "database_name": DATABASE,
        "sqlalchemy_uri": uri,
        "expose_in_sqllab": True,
        "allow_run_async": False,
        "allow_ctas": False,
        "allow_cvas": False,
        "allow_dml": False,
        "allow_file_upload": False,
        # Every query is sent as the person looking, with that person's own token.
        "impersonate_user": True,
        "extra": {
            # Datasets are in the lake or in the warehouse, two catalogs of the one Trino.
            "allow_multi_catalog": True,
            "engine_params": {"connect_args": {"http_scheme": "https", "verify": certificate}},
        },
        "uuid": identifier("database", DATABASE),
        "version": "1.0.0",
    }


def dataset(product: Product, table: ContractObject, metrics: list[semantic.Metric]) -> dict:
    times = [c.name for c in table.properties if c.logical_type in TIME_TYPES]
    return {
        "table_name": table.table,
        "main_dttm_col": times[0] if times else None,
        "description": table.description,
        "schema": product.schema("gold"),
        "catalog": product.spec.engine.catalog,
        "sql": None,
        "extra": json.dumps({"certification": None, "product": product.dag_id}),
        "columns": [
            {
                "column_name": column.name,
                "type": (column.physical_type or "").upper() or None,
                "is_dttm": column.logical_type in TIME_TYPES,
                "is_active": True,
                "groupby": True,
                "filterable": True,
                "description": column.description,
            }
            for column in table.properties
        ],
        "metrics": [
            {
                "metric_name": metric.name,
                "verbose_name": metric.name.replace("_", " ").capitalize(),
                "metric_type": None,
                "expression": metric.expression,
                "description": metric.description,
            }
            for metric in metrics
        ],
        "uuid": identifier("dataset", product.schema("gold"), table.table),
        "database_uuid": identifier("database", DATABASE),
        "version": "1.0.0",
    }


def datasets(products: Iterable[Product]) -> list[dict]:
    """A dataset per table a product's model defines a metric on, once its contract counts."""
    found = []
    for product in products:
        if product.contract.is_draft:
            continue
        by_table: dict[str, list[semantic.Metric]] = {}
        for metric in semantic.metrics(product):
            if metric.table:
                by_table.setdefault(metric.table, []).append(metric)
        for table in product.contract.objects:
            metrics = by_table.get(semantic.table_address(product, table))
            if metrics:
                found.append(dataset(product, table, metrics))
    return found


def assets(products: Iterable[Product], uri: str, certificate: str) -> dict[str, str]:
    """Superset's import bundle: file name to content."""
    files = {
        # A fixed moment: the files say what should be, not when they were written.
        "metadata.yaml": _document(
            {"version": "1.0.0", "type": "assets", "timestamp": "2026-01-01T00:00:00+00:00"}
        ),
        f"databases/{DATABASE}.yaml": _document(database(uri, certificate)),
    }
    for content in datasets(products):
        files[f"datasets/{DATABASE}/{content['table_name']}.yaml"] = _document(content)
    return files


@dataclass(frozen=True)
class Dashboard:
    """A dashboard kept as files, with the gold tables and metrics its charts use."""

    slug: str
    title: str
    description: str
    tables: tuple[tuple[str, str, str], ...]
    metrics: tuple[str, ...]


def dashboards(directory: Path, products: Iterable[Product]) -> list[Dashboard]:
    """Read the dashboard files and resolve every chart to its product's table.

    Raises when a chart uses a dataset no product stands behind.
    """
    by_uuid = {content["uuid"]: content for content in datasets(products)}
    charts = {chart["uuid"]: chart for chart in map(yaml.safe_load, _texts(directory / "charts"))}
    found = []
    for dashboard in map(yaml.safe_load, _texts(directory / "dashboards")):
        tables, metrics = set(), set()
        for component in dashboard["position"].values():
            if not isinstance(component, dict) or component.get("type") != "CHART":
                continue
            chart = charts[component["meta"]["uuid"]]
            if chart["dataset_uuid"] not in by_uuid:
                raise ValueError(
                    f"chart {chart['slice_name']}: no product stands behind its dataset"
                )
            dataset = by_uuid[chart["dataset_uuid"]]
            tables.add((dataset["catalog"], dataset["schema"], dataset["table_name"]))
            defined = {metric["metric_name"] for metric in dataset["metrics"]}
            params = chart.get("params") or {}
            used = [params.get("metric"), *(params.get("metrics") or [])]
            metrics |= {name for name in used if isinstance(name, str) and name in defined}
        found.append(
            Dashboard(
                slug=dashboard["slug"],
                title=dashboard["dashboard_title"],
                description=dashboard.get("description") or "",
                tables=tuple(sorted(tables)),
                metrics=tuple(sorted(metrics)),
            )
        )
    return found


def _texts(directory: Path) -> list[str]:
    return [path.read_text() for path in sorted(directory.glob("*.yaml"))]
