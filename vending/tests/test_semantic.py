from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from vend import scaffold
from vend.product import load_product
from vend.semantic import SEMANTIC_FILE, defined_metrics, metrics, semantic_issues
from vend.validate import validate_product

TABLE = "orders__fct_orders"


def issues(repo: Path, product_dir: Path) -> list[str]:
    return validate_product(product_dir, repo / "dbt", lint=False)


def edit(path: Path, change: Callable[[dict], None]) -> None:
    document = yaml.safe_load(path.read_text())
    change(document)
    path.write_text(yaml.safe_dump(document))


def model(change: Callable[[dict], None]) -> Callable[[Path], None]:
    return lambda product_dir: edit(product_dir / SEMANTIC_FILE, change)


def add_column(product_dir: Path, name: str) -> None:
    edit(
        product_dir / "contract.odcs.yaml",
        lambda c: c["schema"][0]["properties"].append(
            {"name": name, "classification": "internal", "logicalType": "number"}
        ),
    )


def field(name: str, expression: str | None = None) -> dict:
    return {"name": name, "expression": {"sql": expression or name}}


def test_a_scaffolded_product_has_a_valid_model_with_one_metric(
    repo: Path, product_dir: Path
) -> None:
    assert issues(repo, product_dir) == []
    [metric] = metrics(load_product(product_dir))
    assert (metric.name, metric.expression) == ("orders_orders_count", "COUNT(id)")
    assert metric.table == f"lake.sales__gold.{TABLE}"


def test_a_product_without_a_model_is_valid(repo: Path, product_dir: Path) -> None:
    (product_dir / SEMANTIC_FILE).unlink()
    assert issues(repo, product_dir) == []
    assert metrics(load_product(product_dir)) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda m: m.update(version="0.2.0"), "'0.3.0.dev0' was expected"),
        (lambda m: m.update(semantic_model=[]), "Additional properties are not allowed"),
        (lambda m: m.update(name="orders"), "must be named sales__orders"),
        (lambda m: m["datasets"][0].update(name="orders"), "must be named after its table"),
        (
            lambda m: m["datasets"][0].update(source="lake.sales__silver.orders__orders"),
            "not a gold table in a contract",
        ),
        (
            lambda m: m["datasets"][0]["fields"].append(field("amount")),
            "must be a column of orders__fct_orders in the contract",
        ),
        (
            lambda m: m["datasets"][0]["fields"].append(field("id_text", "CAST(id AS VARCHAR)")),
            "a calculation belongs in the gold model",
        ),
        (
            lambda m: m["datasets"][0]["fields"][0]["expression"].update(
                nonportable_dialects=[{"dialect": "TRINO", "expression": "id"}]
            ),
            "write it once, as sql",
        ),
        (
            lambda m: m["datasets"][0]["metrics"][0]["expression"].update(sql="SUM(amount)"),
            "uses amount, which is not a field",
        ),
        (
            lambda m: m["datasets"][0]["metrics"][0]["expression"].update(sql="id"),
            "must aggregate",
        ),
        (
            lambda m: m["datasets"][0]["metrics"][0]["expression"].update(sql="SUM(("),
            "is not an SQL expression",
        ),
        (
            lambda m: m["datasets"][0].update(primary_key=["order_id"]),
            "primary key order_id of dataset orders__fct_orders is not one of its fields",
        ),
        (
            lambda m: m["datasets"][0]["metrics"].append(
                {"name": "orders_orders_count", "expression": {"sql": "COUNT(id)"}}
            ),
            "metric orders_orders_count is defined twice",
        ),
        (
            lambda m: m.update(
                metrics=[{"name": "total", "expression": {"sql": "COUNT(orders.id)"}}]
            ),
            "write dataset.field",
        ),
        (
            lambda m: m.update(
                relationships=[
                    {
                        "name": "to_nowhere",
                        "from": TABLE,
                        "to": "stores__dim_stores",
                        "from_columns": ["id"],
                        "to_columns": ["id"],
                    }
                ]
            ),
            "joins stores__dim_stores, which is not a dataset here",
        ),
    ],
)
def test_model_rules(
    repo: Path, product_dir: Path, change: Callable[[dict], None], expected: str
) -> None:
    model(change)(product_dir)
    assert any(expected in issue for issue in issues(repo, product_dir))


def test_a_metric_over_fields_of_the_contract_is_valid(repo: Path, product_dir: Path) -> None:
    add_column(product_dir, "amount")

    def change(m: dict) -> None:
        m["datasets"][0]["fields"].append(field("amount"))
        m["datasets"][0]["metrics"].append(
            {"name": "revenue", "expression": {"sql": "SUM(amount) / NULLIF(COUNT(id), 0)"}}
        )
        m["metrics"] = [{"name": "total", "expression": {"sql": f"SUM({TABLE}.amount)"}}]

    model(change)(product_dir)
    semantic = [issue for issue in issues(repo, product_dir) if "amount" not in issue]
    assert semantic == []
    assert {m.name for m in metrics(load_product(product_dir))} == {
        "orders_orders_count",
        "revenue",
        "total",
    }


@pytest.fixture
def stores(repo: Path, request_orders: scaffold.ScaffoldRequest) -> Path:
    scaffold.create(replace(request_orders, product="stores", resources=["stores"]), repo)
    return repo / "products" / "sales" / "stores"


def join_stores(m: dict) -> None:
    m["datasets"].append(
        {
            "name": "stores__fct_stores",
            "source": "lake.sales__gold.stores__fct_stores",
            "fields": [field("id")],
        }
    )
    m["relationships"] = [
        {
            "name": "orders_to_stores",
            "from": TABLE,
            "to": "stores__fct_stores",
            "from_columns": ["id"],
            "to_columns": ["id"],
        }
    ]


def test_a_model_may_join_a_table_of_another_product_once_its_contract_is_past_draft(
    repo: Path, product_dir: Path, stores: Path
) -> None:
    model(join_stores)(product_dir)
    assert any("contract is still a draft" in issue for issue in issues(repo, product_dir))


def test_a_metric_on_another_products_table_is_refused(
    repo: Path, product_dir: Path, stores: Path
) -> None:
    def change(m: dict) -> None:
        join_stores(m)
        m["datasets"][1]["metrics"] = [{"name": "n", "expression": {"sql": "COUNT(id)"}}]

    model(change)(product_dir)
    assert any("a metric is defined where its data is" in i for i in issues(repo, product_dir))


def test_a_metric_name_is_used_by_one_product(repo: Path, product_dir: Path, stores: Path) -> None:
    model(lambda m: m["datasets"][0]["metrics"][0].update(name="stores_stores_count"))(product_dir)
    assert any(
        "stores_stores_count is also defined by sales/stores" in issue
        for issue in issues(repo, product_dir)
    )


def test_the_metrics_of_the_other_products_may_be_read_once_for_all(
    repo: Path, product_dir: Path, stores: Path
) -> None:
    model(lambda m: m["datasets"][0]["metrics"][0].update(name="stores_stores_count"))(product_dir)
    products = [load_product(product_dir), load_product(stores)]
    defined = defined_metrics(products)
    assert defined == {product_dir: ["stores_stores_count"], stores: ["stores_stores_count"]}
    assert semantic_issues(products[0], products, defined) == semantic_issues(products[0], products)
    assert any(
        "also defined by sales/stores" in i for i in semantic_issues(*products[:1], products)
    )
