from pathlib import Path

import pytest

from vend import scaffold
from vend.product import Engine


@pytest.fixture
def request_orders() -> scaffold.ScaffoldRequest:
    return scaffold.ScaffoldRequest(
        domain="sales",
        product="orders",
        base_url="https://example.test/api",
        resources=["orders"],
        key="id",
        engine=Engine.DUCKDB,
    )


@pytest.fixture
def repo(tmp_path: Path, request_orders: scaffold.ScaffoldRequest) -> Path:
    """A repository root holding one freshly scaffolded product."""
    scaffold.create(request_orders, tmp_path)
    return tmp_path


@pytest.fixture
def product_dir(repo: Path) -> Path:
    return repo / "products" / "sales" / "orders"
