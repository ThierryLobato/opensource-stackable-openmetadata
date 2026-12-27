from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from vend import scaffold
from vend.product import Engine


def test_plan_lists_every_file(tmp_path: Path, request_orders: scaffold.ScaffoldRequest) -> None:
    files = {p.relative_to(tmp_path).as_posix() for p in scaffold.plan(request_orders, tmp_path)}
    assert files == {
        "products/sales/orders/contract.odcs.yaml",
        "products/sales/orders/product.yml",
        "products/sales/orders/semantic.ossie.yaml",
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


@pytest.mark.parametrize(
    ("engine", "dialect", "reads"),
    [
        (Engine.TRINO, "trino", "declare_landing_table('landing_orders', 'orders')"),
        (Engine.SPARK, "sparksql", "_metadata.file_path"),
        (Engine.POSTGRES, "postgres", "landing.load('orders', 'orders')"),
        (Engine.CLICKHOUSE, "clickhouse", "landing_files('landing_orders', 'orders')"),
    ],
)
def test_other_engines_read_landing_their_own_way_and_set_their_lint_dialect(
    tmp_path: Path,
    request_orders: scaffold.ScaffoldRequest,
    engine: Engine,
    dialect: str,
    reads: str,
) -> None:
    files = scaffold.plan(replace(request_orders, engine=engine), tmp_path)
    models = tmp_path / "dbt" / "models" / "sales" / "orders"
    assert reads in files[models / "bronze" / "orders__raw_orders.sql"]
    for layer, model in (
        ("bronze", "orders__raw_orders"),
        ("silver", "orders__orders"),
        ("gold", "orders__fct_orders"),
    ):
        sql = files[models / layer / f"{model}.sql"]
        assert sql.startswith(f"-- sqlfluff:dialect:{dialect}\n")
        assert "QUALIFY" not in sql
        assert "EXCLUDE" not in sql
    product = yaml.safe_load(files[tmp_path / "products/sales/orders/product.yml"])
    assert product["engine"] == engine.value


@pytest.mark.parametrize(
    ("engine", "reads_bronze"),
    [
        (Engine.DUCKDB, 2),
        (Engine.SPARK, 2),
        (Engine.CLICKHOUSE, 2),
        (Engine.POSTGRES, 2),
        # Trino cannot leave the rank out of a star, so it joins the rows back.
        (Engine.TRINO, 3),
    ],
)
def test_silver_reads_bronze_no_more_than_the_engine_needs(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest, engine: Engine, reads_bronze: int
) -> None:
    files = scaffold.plan(replace(request_orders, engine=engine), tmp_path)
    sql = files[tmp_path / "dbt/models/sales/orders/silver/orders__orders.sql"]
    assert sql.count("{{ ref('orders__raw_orders') }}") == reads_bronze
    assert ("JOIN" in sql) == (engine is Engine.TRINO)
    # The rank picks the row and is no column of silver.
    if "AS load_rank" in sql and engine is not Engine.TRINO:
        assert "SELECT * EXCEPT (load_rank)" in sql


def test_every_engine_names_its_own_landing_source(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    sources = tmp_path / "dbt" / "models" / "sales" / "orders" / "sources.yml"
    located = {
        engine: yaml.safe_load(
            scaffold.plan(replace(request_orders, engine=engine), tmp_path)[sources]
        )["sources"][0]
        for engine in Engine
    }
    assert "read_parquet" in located[Engine.DUCKDB]["meta"]["external_location"]
    assert located[Engine.SPARK]["tables"][0]["identifier"].startswith("s3a://")
    assert located[Engine.TRINO]["schema"] == "sales"
    assert located[Engine.POSTGRES]["schema"] == "sales__landing"
    assert located[Engine.CLICKHOUSE]["schema"] == "landing_sales"
    assert located[Engine.CLICKHOUSE]["tables"][0]["identifier"].endswith("/sales/orders/orders")


def test_params_end_up_in_product_file(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    files = scaffold.plan(replace(request_orders, params={"page_size": "100"}), tmp_path)
    product = yaml.safe_load(files[tmp_path / "products/sales/orders/product.yml"])
    assert product["source"]["params"] == {"page_size": "100"}


def test_key_per_resource(tmp_path: Path, request_orders: scaffold.ScaffoldRequest) -> None:
    request = replace(request_orders, resources=["orders", "products"], keys={"products": "sku"})
    files = {path.name: text for path, text in scaffold.plan(request, tmp_path).items()}
    assert "PARTITION BY sku" in files["orders__products.sql"]
    assert "PARTITION BY id" in files["orders__orders.sql"]
    assert "- name: sku" in files["contract.odcs.yaml"]


def test_key_for_unknown_resource_rejected(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    with pytest.raises(ValueError, match="not loaded"):
        scaffold.plan(replace(request_orders, keys={"menu": "sku"}), tmp_path)


def test_kind_names_the_gold_table(
    tmp_path: Path, request_orders: scaffold.ScaffoldRequest
) -> None:
    request = replace(request_orders, kind=scaffold.Kind.DIM)
    files = {path.name: text for path, text in scaffold.plan(request, tmp_path).items()}
    assert "orders__dim_orders.sql" in files
    assert "physicalName: orders__dim_orders" in files["contract.odcs.yaml"]
    assert "- name: orders__dim_orders" in files["schema.yml"]
