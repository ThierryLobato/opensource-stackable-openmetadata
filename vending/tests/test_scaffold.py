from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from vend import scaffold
from vend.product import Engine


def test_plan_lists_every_file(tmp_path: Path, request_orders: scaffold.ScaffoldRequest) -> None:
    files = {str(p.relative_to(tmp_path)) for p in scaffold.plan(request_orders, tmp_path)}
    assert files == {
        "products/sales/orders/contract.odcs.yaml",
        "products/sales/orders/product.yml",
        "dbt/models/sales/orders/sources.yml",
        "dbt/models/sales/orders/schema.yml",
        "dbt/models/sales/orders/bronze/orders__raw_orders.sql",
        "dbt/models/sales/orders/silver/orders__orders.sql",
        "dbt/models/sales/orders/gold/orders__fct_orders.sql",
    }


def test_generated_yaml_parses(tmp_path: Path, request_orders: scaffold.ScaffoldRequest) -> None:
    for path, content in scaffold.plan(request_orders, tmp_path).items():
        if path.suffix in {".yml", ".yaml"}:
            assert yaml.safe_load(content), path


def test_models_keep_dbt_jinja(tmp_path: Path, request_orders: scaffold.ScaffoldRequest) -> None:
    files = scaffold.plan(request_orders, tmp_path)
    models = tmp_path / "dbt" / "models" / "sales" / "orders"
    assert (
        "{{ source('landing_orders', 'orders') }}"
        in files[models / "bronze" / "orders__raw_orders.sql"]
    )
    assert "{{ ref('orders__orders') }}" in files[models / "gold" / "orders__fct_orders.sql"]
    assert "[[" not in "".join(files.values())


def test_one_model_chain_per_resource(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    request = replace(request_orders, resources=["orders", "order_lines"])
    files = scaffold.plan(request, tmp_path)
    assert sum(path.suffix == ".sql" for path in files) == 6
    contract = yaml.safe_load(files[tmp_path / "products/sales/orders/contract.odcs.yaml"])
    assert [obj["name"] for obj in contract["schema"]] == [
        "orders__fct_orders",
        "orders__fct_order_lines",
    ]


def test_create_refuses_to_overwrite(repo: Path, request_orders: scaffold.ScaffoldRequest) -> None:
    with pytest.raises(FileExistsError):
        scaffold.create(request_orders, repo)


@pytest.mark.parametrize("change", [{"domain": "Sales"}, {"product": "web__orders"}])
def test_invalid_names_rejected(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest, change: dict
) -> None:
    with pytest.raises(ValueError, match="snake_case"):
        scaffold.plan(replace(request_orders, **change), tmp_path)


def test_engine_without_templates_rejected(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    with pytest.raises(ValueError, match="no templates"):
        scaffold.plan(replace(request_orders, engine=Engine.TRINO), tmp_path)
