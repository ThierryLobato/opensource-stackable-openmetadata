from pathlib import Path

import pytest
import yaml

from vend import superset
from vend.product import load_product
from vend.semantic import SEMANTIC_FILE

URI = "trino://trino:8443/lake"
CERTIFICATE = "/tls/ca.pem"


def activate(product_dir: Path) -> None:
    path = product_dir / "contract.odcs.yaml"
    contract = yaml.safe_load(path.read_text())
    contract["status"] = "active"
    path.write_text(yaml.safe_dump(contract))


def test_a_dataset_takes_its_columns_from_the_contract_and_its_metrics_from_the_model(
    product_dir: Path,
) -> None:
    activate(product_dir)

    [dataset] = superset.datasets([load_product(product_dir)])

    assert (dataset["table_name"], dataset["schema"], dataset["catalog"]) == (
        "orders__fct_orders",
        "sales__gold",
        "lake",
    )
    assert [column["column_name"] for column in dataset["columns"]] == ["id", "_loaded_at"]
    assert dataset["main_dttm_col"] == "_loaded_at"
    assert [(m["metric_name"], m["expression"]) for m in dataset["metrics"]] == [
        ("orders_orders_count", "COUNT(id)")
    ]


def test_a_draft_product_is_not_shown(product_dir: Path) -> None:
    assert superset.datasets([load_product(product_dir)]) == []


def test_a_product_without_a_model_is_not_shown(product_dir: Path) -> None:
    activate(product_dir)
    (product_dir / SEMANTIC_FILE).unlink()
    assert superset.datasets([load_product(product_dir)]) == []


def test_the_files_are_the_same_on_every_run_and_the_connection_impersonates(
    product_dir: Path,
) -> None:
    activate(product_dir)
    product = load_product(product_dir)

    files = superset.assets([product], URI, CERTIFICATE)

    assert files == superset.assets([product], URI, CERTIFICATE)
    assert set(files) == {
        "metadata.yaml",
        "databases/Trino.yaml",
        "datasets/Trino/orders__fct_orders.yaml",
    }
    database = yaml.safe_load(files["databases/Trino.yaml"])
    dataset = yaml.safe_load(files["datasets/Trino/orders__fct_orders.yaml"])
    assert database["impersonate_user"] is True
    assert database["allow_dml"] is False
    assert database["extra"]["engine_params"]["connect_args"]["verify"] == CERTIFICATE
    assert dataset["database_uuid"] == database["uuid"]


def write_dashboard(directory: Path, dataset_uuid: str) -> None:
    (directory / "charts").mkdir(parents=True)
    (directory / "dashboards").mkdir()
    (directory / "charts" / "count.yaml").write_text(
        yaml.safe_dump(
            {
                "slice_name": "Orders",
                "viz_type": "big_number_total",
                "params": {"metric": "orders_orders_count", "metrics": [{"label": "adhoc"}]},
                "uuid": "chart-1",
                "dataset_uuid": dataset_uuid,
            }
        )
    )
    (directory / "dashboards" / "orders.yaml").write_text(
        yaml.safe_dump(
            {
                "dashboard_title": "Orders",
                "slug": "orders",
                "position": {
                    "DASHBOARD_VERSION_KEY": "v2",
                    "CHART-1": {"type": "CHART", "meta": {"uuid": "chart-1"}},
                },
            }
        )
    )


def test_a_dashboard_knows_the_tables_and_metrics_its_charts_use(
    product_dir: Path, tmp_path: Path
) -> None:
    activate(product_dir)
    product = load_product(product_dir)
    [dataset] = superset.datasets([product])
    write_dashboard(tmp_path / "boards", dataset["uuid"])

    [dashboard] = superset.dashboards(tmp_path / "boards", [product])

    assert dashboard.slug == "orders"
    assert dashboard.tables == (("lake", "sales__gold", "orders__fct_orders"),)
    assert dashboard.metrics == ("orders_orders_count",)


def test_a_chart_on_a_dataset_without_a_product_is_refused(
    product_dir: Path, tmp_path: Path
) -> None:
    activate(product_dir)
    write_dashboard(tmp_path / "boards", "not-a-dataset")

    with pytest.raises(ValueError, match="no product stands behind"):
        superset.dashboards(tmp_path / "boards", [load_product(product_dir)])
