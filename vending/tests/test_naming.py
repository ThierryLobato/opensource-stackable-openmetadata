import pytest

from vend import naming


@pytest.mark.parametrize("name", ["sales", "order_lines", "a1", "web_shop_2"])
def test_valid_names(name: str) -> None:
    assert naming.is_valid_name(name)


@pytest.mark.parametrize(
    "name", ["Sales", "1orders", "order__lines", "orders_", "_orders", "a-b", ""]
)
def test_invalid_names(name: str) -> None:
    assert not naming.is_valid_name(name)


def test_derived_names() -> None:
    assert naming.dag_id("sales", "orders") == "sales__orders"
    assert naming.schema("sales", "gold") == "sales__gold"
    assert naming.model_name("orders", "fct_orders") == "orders__fct_orders"
    assert naming.model_path("sales", "orders") == "models/sales/orders"


def test_artifacts_are_kept_under_the_domain() -> None:
    assert naming.artifacts_path("sales", "orders") == "sales/orders"


def test_a_connection_and_a_secret_of_one_identity_are_named_alike() -> None:
    assert naming.identity_secret("landing_sales_writer") == "identity-landing-sales-writer"


def test_a_connection_to_a_store_is_of_one_domain_and_one_role() -> None:
    assert naming.store_connection("clickhouse", "sales") == "clickhouse_sales"
    assert naming.store_connection("clickhouse", "sales", "test") == "test_sales__clickhouse"
