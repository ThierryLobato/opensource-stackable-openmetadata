from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from vend import dependencies, scaffold
from vend.product import Product, load_valid_products
from vend.validate import validate_product


@pytest.fixture
def two_products(repo: Path, request_orders: scaffold.ScaffoldRequest) -> Path:
    """The orders product plus a menu product, with orders gold reading the menu."""
    scaffold.create(replace(request_orders, product="menu", resources=["products"]), repo)
    gold = repo / "dbt" / "models" / "sales" / "orders" / "gold" / "orders__fct_orders.sql"
    gold.write_text(
        "SELECT * FROM {{ ref('orders__orders') }} AS o\n"
        'LEFT JOIN {{ ref( "menu__fct_products" ) }} AS m ON o.sku = m.sku\n'
    )
    return repo


def products(repo: Path) -> dict[str, Product]:
    return {p.name: p for p in load_valid_products(repo / "products")}


def issues(repo: Path, product: str, domain: str = "sales") -> list[str]:
    return validate_product(repo / "products" / domain / product, repo / "dbt", lint=False)


def test_upstream_derived_from_refs(two_products: Path) -> None:
    loaded = products(two_products)
    upstream = dependencies.upstream_products(
        loaded["orders"], list(loaded.values()), two_products / "dbt"
    )
    assert [p.name for p in upstream] == ["menu"]


def test_own_refs_are_not_upstream(two_products: Path) -> None:
    loaded = products(two_products)
    assert (
        dependencies.upstream_products(loaded["menu"], list(loaded.values()), two_products / "dbt")
        == []
    )


def test_python_model_refs_count(two_products: Path) -> None:
    gold = two_products / "dbt" / "models" / "sales" / "menu" / "gold"
    (gold / "menu__extra.py").write_text(
        'def model(dbt, session):\n    dbt.ref("orders__orders")\n'
    )
    loaded = products(two_products)
    assert dependencies.foreign_refs(loaded["menu"], two_products / "dbt") == {
        "orders__orders": "orders"
    }


def test_dependent_product_is_valid_without_schedule(two_products: Path) -> None:
    assert issues(two_products, "orders") == []


def test_schedule_on_dependent_product_rejected(two_products: Path) -> None:
    path = two_products / "products" / "sales" / "orders" / "product.yml"
    document = yaml.safe_load(path.read_text())
    document["schedule"] = "@daily"
    path.write_text(yaml.safe_dump(document))
    assert any("remove the schedule" in issue for issue in issues(two_products, "orders"))


def test_ref_to_unknown_product_reported(two_products: Path) -> None:
    gold = two_products / "dbt" / "models" / "sales" / "menu" / "gold" / "menu__fct_products.sql"
    gold.write_text("SELECT * FROM {{ ref('ghost__things') }}\n")
    assert any("ghost__things" in issue for issue in issues(two_products, "menu"))


def test_circle_reported(two_products: Path) -> None:
    silver = two_products / "dbt" / "models" / "sales" / "menu" / "silver" / "menu__products.sql"
    silver.write_text("SELECT * FROM {{ ref('orders__orders') }}\n")
    found = [issue for issue in issues(two_products, "menu") if "circle" in issue]
    assert found == ["products read each other in a circle: menu -> orders -> menu"]


def test_same_product_name_in_two_domains_reported(
    repo: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    scaffold.create(replace(request_orders, domain="finance"), repo)
    assert any("unique" in issue for issue in issues(repo, "orders", "finance"))
