from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from vend.product import Engine, ProductSpec, load_product, product_directories

SOURCE = {"type": "rest_api", "base_url": "https://example.test", "resources": ["orders"]}


def test_defaults() -> None:
    spec = ProductSpec.model_validate({"apiVersion": "v1", "source": SOURCE})
    assert spec.engine is Engine.DUCKDB
    assert spec.schedule is None
    assert spec.contract == "contract.odcs.yaml"


@pytest.mark.parametrize(
    "schedule",
    ["0 6 * * *", "@daily", "*/15 8-18 * * mon-fri", "0 0 1,15 jan-jun 0", "5 4 * * 7"],
)
def test_schedule_accepted(schedule: str) -> None:
    spec = ProductSpec.model_validate({"apiVersion": "v1", "source": SOURCE, "schedule": schedule})
    assert spec.schedule == schedule


@pytest.mark.parametrize(
    "override",
    [
        {"schedule": "every day"},
        {"schedule": "99 * * * *"},
        {"schedule": "* 24 * * *"},
        {"schedule": "a b c d e"},
        {"schedule": "*/0 * * * *"},
        {"schedule": "0 6 * * mon-"},
        {"schedule": "@sometimes"},
        {"engine": "snowflake"},
        {"owner": "someone"},
        {"source": {**SOURCE, "resources": []}},
        {"source": {**SOURCE, "resources": ["Order-Lines"]}},
        {"source": {**SOURCE, "base_url": "ftp://example.test"}},
        {"source": {**SOURCE, "type": "sql_database"}},
        {"source": {**SOURCE, "base_url": "https://example.test/{{ var.value.secret }}"}},
        {"source": {**SOURCE, "base_url": "http://keycloak:8080/admin"}},
        {"source": {**SOURCE, "base_url": "http://localhost:9000"}},
        {"source": {**SOURCE, "base_url": "http://169.254.169.254/latest"}},
        {"source": {**SOURCE, "base_url": "http://10.0.0.5/api"}},
        {"source": {**SOURCE, "base_url": "http://[::1]/api"}},
        {"source": {**SOURCE, "base_url": "http://trino.default.svc.cluster.local:8443"}},
        {"source": {**SOURCE, "params": {"since": "{{ conn.domain_finance.password }}"}}},
        {"source": {**SOURCE, "params": {"{% raw %}": "x"}}},
        {"contract": "../../finance/ledger/contract.odcs.yaml"},
        {"contract": "/etc/passwd"},
    ],
)
def test_invalid_spec_rejected(override: dict) -> None:
    with pytest.raises(ValidationError):
        ProductSpec.model_validate({"apiVersion": "v1", "source": SOURCE, **override})


def test_load_product_derives_identity_from_path(product_dir: Path) -> None:
    product = load_product(product_dir)
    assert (product.domain, product.name) == ("sales", "orders")
    assert product.dag_id == "sales__orders"
    assert product.schema("gold") == "sales__gold"
    assert product.contract.objects[0].table == "orders__fct_orders"


def test_product_directories_finds_only_products(repo: Path, product_dir: Path) -> None:
    (repo / "products" / "sales" / "notes").mkdir()
    assert product_directories(repo / "products") == [product_dir]


def test_committed_json_schema_is_current() -> None:
    committed = Path(__file__).parents[2] / "products" / "product.schema.json"
    assert yaml.safe_load(committed.read_text()) == ProductSpec.model_json_schema()


def test_product_file_states_its_format_version() -> None:
    with pytest.raises(ValidationError):
        ProductSpec.model_validate({"source": SOURCE})
    with pytest.raises(ValidationError):
        ProductSpec.model_validate({"apiVersion": "v2", "source": SOURCE})
