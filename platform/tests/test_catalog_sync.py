"""What the catalog sync writes to OpenMetadata, against one that only exists here."""

import json
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from conftest import a_product
from platform_doubles import FakeOpenMetadata

from vend.product import Engine, Product

GOLD = "duckdb.lake.sales__gold"


@pytest.fixture
def api() -> FakeOpenMetadata:
    return FakeOpenMetadata()


@pytest.fixture
def orders(catalog_sync: ModuleType, tmp_path: Path) -> Product:
    product = a_product(tmp_path, "sales", "orders")
    catalog_sync.BUILDERS[product.name] = product.spec.engine
    return product


@pytest.fixture
def lake(api: FakeOpenMetadata, orders: Product) -> FakeOpenMetadata:
    """The tables of orders in every layer, and one of another product beside them."""
    api.add_table("duckdb.lake.sales__bronze.orders__raw_orders")
    api.add_table("duckdb.lake.sales__silver.orders__orders")
    api.add_table(f"{GOLD}.orders__fct_orders", {"id": [], "_loaded_at": [], "note": []})
    api.add_table(f"{GOLD}.orders__helper")
    api.add_table(f"{GOLD}.menu__dim_products")
    return api


def patches(api: FakeOpenMetadata, path: str) -> dict[str, object]:
    """Patch path to value, of everything patched on this entity."""
    return {op["path"]: op["value"] for sent in api.wrote("PATCH", path) for op in sent.json}


def test_each_engine_gets_a_service_with_only_the_tables_it_builds(
    catalog_sync: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "WAREHOUSE_HOST": "postgres",
        "WAREHOUSE_USER": "catalog_reader",
        "WAREHOUSE_PASSWORD": "x",
        "CLICKHOUSE_HOST": "clickhouse",
        "CLICKHOUSE_USER": "catalog_reader",
        "CLICKHOUSE_PASSWORD": "x",
        "TRINO_HOST": "trino",
        "TRINO_PORT": "8443",
        "TRINO_CA": "/ca.crt",
        "LAKE_CLIENT_ID": "openmetadata",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(catalog_sync, "trino_token", lambda: "t")
    sources: list[dict] = []
    monkeypatch.setattr(catalog_sync, "run_workflow", sources.append)
    catalog_sync.BUILDERS.update(
        orders=Engine.DUCKDB,
        menu=Engine.DUCKDB,
        prices=Engine.TRINO,
        ledger=Engine.POSTGRES,
        events=Engine.CLICKHOUSE,
    )
    catalog_sync.ingest_tables()
    found = {source["serviceName"]: source for source in sources}
    assert set(found) == {"duckdb", "trino", "postgres", "clickhouse"}
    filters = {
        name: source["sourceConfig"]["config"]["tableFilterPattern"]
        for name, source in found.items()
    }
    assert filters["duckdb"]["includes"] == ["^menu__.*", "^orders__.*"]
    assert filters["trino"]["includes"] == ["^prices__.*"]
    assert filters["postgres"]["includes"] == ["^ledger__.*"]
    assert filters["clickhouse"]["includes"] == ["^events__.*"]
    assert all(one["excludes"] == [".*__dbt_.*"] for one in filters.values())
    assert found["duckdb"]["serviceConnection"]["config"]["type"] == "Trino"
    assert found["duckdb"]["serviceConnection"]["config"]["catalog"] == "lake"
    assert found["duckdb"]["serviceConnection"]["config"]["username"] == (
        "service-account-openmetadata"
    )
    assert found["postgres"]["serviceConnection"]["config"]["username"] == "catalog_reader"
    assert found["postgres"]["serviceConnection"]["config"]["database"] == "warehouse"
    clickhouse = found["clickhouse"]["serviceConnection"]["config"]
    assert (clickhouse["username"], clickhouse["databaseName"]) == ("catalog_reader", "clickhouse")


def test_a_table_is_kept_under_its_engine_and_then_under_where_it_is_stored(
    catalog_sync: ModuleType,
) -> None:
    catalog_sync.BUILDERS.update(orders=Engine.SPARK, ledger=Engine.POSTGRES)
    address = catalog_sync.table_address
    assert (
        address("sales__gold", "orders__fct_orders") == "spark.lake.sales__gold.orders__fct_orders"
    )
    assert address("finance__gold", "ledger__x") == "postgres.warehouse.finance__gold.ledger__x"


def test_small_things(catalog_sync: ModuleType) -> None:
    assert catalog_sync.team_name("sales", "owner") == "domain-sales-owner"
    assert catalog_sync.label("Engine", "duckdb")["tagFQN"] == "Engine.duckdb"
    tags = [{"tagFQN": "Engine.trino"}, {"tagFQN": "Tier.Tier1"}, {"tagFQN": "EngineRoom.x"}]
    assert catalog_sync.without(tags, "Engine") == tags[1:]
    checks = [{"result": "passed"}, {"result": "failed"}, {"result": "error"}]
    assert catalog_sync.tally(checks) == {"passed": 1, "failed": 2, "total": 3}
    assert catalog_sync.tally([]) == {"passed": 0, "failed": 0, "total": 0}


def test_teams_and_domains_follow_the_groups_of_the_identity_provider(
    catalog_sync: ModuleType, api: FakeOpenMetadata, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IDP_CLIENT_ID", "domain-reader")
    monkeypatch.setenv("IDP_CLIENT_SECRET", "x")
    groups = {
        "domain-sales-owner": ["anna", "service-account-svc-sales"],
        "domain-sales-consumer": ["bob"],
        "domain-hr-consumer": ["anna"],
        "platform-admins": ["anna"],
    }
    monkeypatch.setattr(catalog_sync.idp, "group_members", lambda *_: groups)
    api.answers[("GET", "/users")] = {"data": [{"name": "anna", "id": "u-anna"}]}
    assert catalog_sync.mirror_identity_provider(api) == {"sales"}
    teams = {sent.json["name"]: sent.json for sent in api.wrote("PUT", "/teams")}
    assert set(teams) == {"domain-sales-owner", "domain-sales-consumer"}
    # Someone who never logged in is not known yet, and a team cannot hold them.
    assert teams["domain-sales-owner"]["users"] == ["u-anna"]
    assert teams["domain-sales-consumer"]["users"] == []
    [domain] = api.wrote("PUT", "/domains")
    assert domain.json["name"] == "sales"
    assert domain.json["owners"] == [{"id": "id-domain-sales-owner", "type": "team"}]


def test_a_tag_whose_meaning_changed_gets_the_new_one(
    catalog_sync: ModuleType, api: FakeOpenMetadata
) -> None:
    api.answers[("PUT", "/tags")] = {"id": "tag-1", "description": "what it said before"}
    catalog_sync.ensure_tags(api, "Engine", "The engines.", {"duckdb": "what it says now"})
    assert patches(api, "/tags/tag-1") == {"/description": "what it says now"}
    api.sent.clear()
    api.answers[("PUT", "/tags")] = {"id": "tag-1", "description": "what it says now"}
    catalog_sync.ensure_tags(api, "Engine", "The engines.", {"duckdb": "what it says now"})
    assert api.wrote("PATCH", "/tags") == []


def test_an_engine_without_a_service_is_passed_over(
    catalog_sync: ModuleType, api: FakeOpenMetadata
) -> None:
    api.answers[("GET", "/services/databaseServices/name/duckdb")] = {"id": "s-duckdb"}
    api.answers[("GET", "/databases/name/duckdb.lake")] = {"id": "d-lake"}
    catalog_sync.describe_engines(api)
    assert {sent.path for sent in api.wrote("PATCH", "/")} == {
        "/services/databaseServices/s-duckdb",
        "/databases/d-lake",
    }
    said = patches(api, "/services/databaseServices/s-duckdb")["/description"]
    assert "through Trino" in said


def test_a_column_gets_the_classification_of_the_contract_in_place_of_an_earlier_one(
    catalog_sync: ModuleType, api: FakeOpenMetadata
) -> None:
    earlier = [{"tagFQN": "DataClassification.public"}, {"tagFQN": "PII.Sensitive"}]
    table = api.add_table(f"{GOLD}.orders__fct_orders", {"id": earlier, "note": [], "email": []})
    catalog_sync.tag_columns(api, table, {"id": "internal", "email": "confidential"})
    patched = patches(api, "/tables/t-orders__fct_orders")
    assert set(patched) == {"/columns/0/tags", "/columns/2/tags"}
    assert [tag["tagFQN"] for tag in patched["/columns/0/tags"]] == [
        "PII.Sensitive",
        "DataClassification.internal",
    ]
    assert [tag["tagFQN"] for tag in patched["/columns/2/tags"]] == [
        "DataClassification.confidential"
    ]


def test_a_table_without_a_classified_column_is_not_written_to(
    catalog_sync: ModuleType, api: FakeOpenMetadata
) -> None:
    table = api.add_table(f"{GOLD}.orders__fct_orders", {"id": []})
    catalog_sync.tag_columns(api, table, {})
    assert api.wrote("PATCH", "/") == []


def test_the_dag_is_named_on_every_edge_from_a_table_and_what_dbt_recorded_stays(
    catalog_sync: ModuleType, api: FakeOpenMetadata
) -> None:
    table = api.add_table(f"{GOLD}.orders__fct_orders")
    api.answers[("GET", "/lineage/table/t-orders__fct_orders")] = {
        "nodes": [{"id": "t-up", "type": "table"}, {"id": "c-up", "type": "container"}],
        "upstreamEdges": [
            {
                "fromEntity": "t-up",
                "toEntity": table["id"],
                "lineageDetails": {"sqlQuery": "SELECT 1", "source": "DbtLineage", "other": 1},
            },
            {"fromEntity": "c-up", "toEntity": table["id"]},
            {"fromEntity": "t-up", "toEntity": "t-somewhere-else"},
        ],
    }
    catalog_sync.attribute_lineage(api, table, {"id": "p-1"})
    [edge] = [sent.json["edge"] for sent in api.wrote("PUT", "/lineage")]
    assert edge["fromEntity"] == {"id": "t-up", "type": "table"}
    assert edge["lineageDetails"] == {
        "sqlQuery": "SELECT 1",
        "source": "DbtLineage",
        "pipeline": {"id": "p-1", "type": "pipeline"},
    }


def outcome_file(catalog_sync: ModuleType, product: Product, result: str) -> None:
    file = catalog_sync.TARGET / product.dag_id / "contract_test.json"
    file.parent.mkdir(parents=True)
    checks = [
        {"name": "has id", "category": "schema", "result": "passed"},
        {"name": "row count", "category": "quality", "result": result},
    ]
    file.write_text(
        json.dumps(
            {"result": result, "timestampEnd": "2026-12-21T10:00:00+00:00", "checks": checks}
        )
    )


def test_what_the_contract_test_found_is_read_from_what_the_run_left(
    catalog_sync: ModuleType, orders: Product
) -> None:
    assert catalog_sync.contract_outcome(orders) is None
    outcome_file(catalog_sync, orders, "failed")
    outcome = catalog_sync.contract_outcome(orders)
    assert outcome["contractExecutionStatus"] == "Failed"
    assert outcome["result"] == "datacontract test in DAG sales__orders: row count"
    assert outcome["schemaValidation"] == {"passed": 1, "failed": 0, "total": 1}
    assert outcome["qualityValidation"] == {"passed": 0, "failed": 1, "total": 1}
    assert outcome["timestamp"] == 1797847200000


def test_the_artifacts_of_a_product_that_never_ran_are_not_loaded(
    catalog_sync: ModuleType, orders: Product, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources: list[dict] = []
    monkeypatch.setattr(catalog_sync, "run_workflow", sources.append)
    assert catalog_sync.ingest_dbt(orders) is False
    assert sources == []
    target = catalog_sync.TARGET / orders.dag_id / "duckdb"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text("{}")
    assert catalog_sync.ingest_dbt(orders) is True
    [source] = sources
    config = source["sourceConfig"]["config"]
    assert source["serviceName"] == "duckdb"
    assert config["tableFilterPattern"]["includes"] == ["^orders__.*"]
    assert "dbtRunResultsFilePath" not in config["dbtConfigSource"]


def test_a_product_gets_owner_and_engine_on_its_own_tables_and_on_no_other(
    catalog_sync: ModuleType, lake: FakeOpenMetadata, orders: Product
) -> None:
    lake.held["t-orders__helper"]["tags"] = [{"tagFQN": "Engine.trino"}, {"tagFQN": "Tier.Tier1"}]
    assert catalog_sync.govern(lake, orders) == 4
    own = {"t-orders__raw_orders", "t-orders__orders", "t-orders__fct_orders", "t-orders__helper"}
    owners = [{"id": "id-domain-sales-owner", "type": "team"}]
    for table in own:
        assert patches(lake, f"/tables/{table}")["/owners"] == owners
    assert lake.wrote("PATCH", "/tables/t-menu__dim_products") == []
    assert [tag["tagFQN"] for tag in patches(lake, "/tables/t-orders__helper")["/tags"]] == [
        "Tier.Tier1",
        "Engine.duckdb",
    ]
    [in_domain] = lake.wrote("PUT", "/domains/sales/assets/add")
    assert {asset["id"] for asset in in_domain.json["assets"]} == own


def test_only_the_tables_of_the_contract_are_what_a_product_offers(
    catalog_sync: ModuleType, lake: FakeOpenMetadata, orders: Product
) -> None:
    catalog_sync.govern(lake, orders)
    [ports] = lake.wrote("PUT", "/dataProducts/sales__orders/outputPorts/add")
    assert ports.json["assets"] == [{"id": "t-orders__fct_orders", "type": "table"}]
    [contract] = lake.wrote("PUT", "/dataContracts/odcs/yaml")
    assert contract.params["entityId"] == "t-orders__fct_orders"
    assert contract.data == orders.contract_path.read_bytes()
    patched = patches(lake, "/dataContracts/c-orders__fct_orders")
    assert patched["/security"] == {"dataClassification": "internal"}
    columns = patches(lake, "/tables/t-orders__fct_orders")
    assert {"/columns/0/tags", "/columns/1/tags"} <= set(columns)
    assert "/columns/2/tags" not in columns


def test_the_pipeline_of_a_product_has_the_tasks_of_its_dag_in_order(
    catalog_sync: ModuleType, lake: FakeOpenMetadata, orders: Product
) -> None:
    catalog_sync.govern(lake, orders)
    [pipeline] = lake.wrote("PUT", "/pipelines")
    assert [(task["name"], task["downstreamTasks"]) for task in pipeline.json["tasks"]] == [
        ("ingest", ["dbt_bronze"]),
        ("dbt_bronze", ["dbt_build"]),
        ("dbt_build", ["contract_test"]),
        ("contract_test", []),
    ]
    landed = [
        sent.json["edge"]
        for sent in lake.wrote("PUT", "/lineage")
        if sent.json["edge"]["fromEntity"]["type"] == "container"
    ]
    assert [edge["toEntity"] for edge in landed] == [
        {"id": "t-orders__raw_orders", "type": "table"}
    ]
    assert landed[0]["lineageDetails"]["pipeline"] == {"id": "id-sales__orders", "type": "pipeline"}
    [folder, files] = lake.wrote("PUT", "/containers")
    assert folder.json["fullPath"] == "s3://landing/sales/orders"
    assert files.json["fullPath"] == "s3://landing/sales/orders/orders"


def test_an_outcome_of_the_contract_test_is_recorded_once(
    catalog_sync: ModuleType, lake: FakeOpenMetadata, orders: Product
) -> None:
    outcome_file(catalog_sync, orders, "passed")
    catalog_sync.govern(lake, orders)
    [result] = lake.wrote("PUT", "/dataContracts/c-orders__fct_orders/results")
    assert result.json["contractExecutionStatus"] == "Success"
    assert result.json["dataContractFQN"] == "contract.orders__fct_orders"
    lake.sent.clear()
    lake.answers[("GET", "/dataContracts/c-orders__fct_orders")] = {
        "latestResult": {"timestamp": result.json["timestamp"]}
    }
    catalog_sync.govern(lake, orders)
    assert lake.wrote("PUT", "/dataContracts/c-orders__fct_orders/results") == []


def test_a_product_that_has_no_table_yet_is_not_written_about(
    catalog_sync: ModuleType, api: FakeOpenMetadata, orders: Product
) -> None:
    api.add_table(f"{GOLD}.menu__dim_products")
    assert catalog_sync.govern(api, orders) == 0
    assert [sent for sent in api.sent if sent.method != "GET"] == []


def test_a_metric_is_computed_from_its_table_and_belongs_to_the_domain(
    catalog_sync: ModuleType, lake: FakeOpenMetadata, orders: Product
) -> None:
    assert catalog_sync.publish_metrics(lake, orders) == {"orders_orders_count"}
    [metric] = lake.wrote("PUT", "/metrics")
    assert metric.json["domains"] == ["sales"]
    assert metric.json["owners"] == [{"id": "id-domain-sales-owner", "type": "team"}]
    [edge] = [sent.json["edge"] for sent in lake.wrote("PUT", "/lineage")]
    assert edge["fromEntity"] == {"id": "t-orders__fct_orders", "type": "table"}
    assert edge["toEntity"] == {"id": "id-orders_orders_count", "type": "metric"}


def test_a_metric_of_a_table_that_is_not_built_yet_is_kept_without_lineage(
    catalog_sync: ModuleType, api: FakeOpenMetadata, orders: Product
) -> None:
    assert catalog_sync.publish_metrics(api, orders) == {"orders_orders_count"}
    assert len(api.wrote("PUT", "/metrics")) == 1
    assert api.wrote("PUT", "/lineage") == []


def test_a_dashboard_is_built_on_the_tables_that_are_there(
    catalog_sync: ModuleType, lake: FakeOpenMetadata, orders: Product
) -> None:
    board = SimpleNamespace(
        slug="board",
        title="Board",
        description="d",
        tables=[
            ("lake", "sales__gold", "orders__fct_orders"),
            ("lake", "sales__gold", "orders__fct_later"),
        ],
        metrics=["orders_orders_count"],
    )
    assert catalog_sync.publish_dashboard(lake, board) == 2
    sources = [sent.json["edge"]["fromEntity"]["id"] for sent in lake.wrote("PUT", "/lineage")]
    assert sources == ["t-orders__fct_orders", "id-orders_orders_count"]


class Run:
    """One run of main with every step replaced, and which steps it took for what."""

    def __init__(self, sync: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        self.api = FakeOpenMetadata()
        self.domains = {"sales", "finance"}
        self.failing: set[str] = set()
        self.governed: list[str] = []
        self.kept_metrics: list[set[str]] = []
        monkeypatch.setattr(sync, "Api", lambda: self.api)
        for step in ("fetch_artifacts", "ingest_tables", "ensure_classification_tags"):
            monkeypatch.setattr(sync, step, lambda *_: None)
        monkeypatch.setattr(sync, "describe_engines", lambda _api: None)
        monkeypatch.setattr(sync, "mirror_identity_provider", lambda _api: self.domains)
        monkeypatch.setattr(sync, "ingest_dbt", lambda _product: False)
        monkeypatch.setattr(sync, "govern", self.govern)
        monkeypatch.setattr(sync, "publish_metrics", lambda _api, product: {product.name})
        monkeypatch.setattr(sync, "remove_other_metrics", self.remove_other_metrics)
        monkeypatch.setattr(sync.superset, "dashboards", lambda *_: [])

    def govern(self, _api: FakeOpenMetadata, product: Product) -> int:
        if product.name in self.failing:
            raise RuntimeError("the catalog did not answer")
        self.governed.append(product.dag_id)
        return 1

    def remove_other_metrics(self, _api: FakeOpenMetadata, defined: set[str]) -> list[str]:
        self.kept_metrics.append(defined)
        return []


@pytest.fixture
def run(catalog_sync: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Run:
    a_product(tmp_path, "sales", "orders")
    a_product(tmp_path, "finance", "prices", Engine.TRINO)
    return Run(catalog_sync, monkeypatch)


def test_a_run_governs_every_product_and_then_removes_the_metrics_none_defines(
    catalog_sync: ModuleType, run: Run
) -> None:
    assert catalog_sync.main() == 0
    assert sorted(run.governed) == ["finance__prices", "sales__orders"]
    assert run.kept_metrics == [{"orders", "prices"}]
    assert catalog_sync.BUILDERS == {"orders": Engine.DUCKDB, "prices": Engine.TRINO}
    services = {sent.json["name"] for sent in run.api.wrote("PUT", "/services/")}
    assert services == {"airflow", "landing", "streamlit", "superset"}


def test_a_product_of_a_domain_the_identity_provider_does_not_have_is_not_governed(
    catalog_sync: ModuleType, run: Run
) -> None:
    run.domains = {"sales"}
    assert catalog_sync.main() == 1
    assert run.governed == ["sales__orders"]


def test_a_product_that_fails_does_not_stop_the_others_and_no_metric_is_removed(
    catalog_sync: ModuleType, run: Run
) -> None:
    run.failing = {"prices"}
    assert catalog_sync.main() == 1
    assert run.governed == ["sales__orders"]
    assert run.kept_metrics == []


def test_a_product_that_does_not_load_is_left_out_and_the_others_go_on(
    catalog_sync: ModuleType, run: Run, tmp_path: Path
) -> None:
    (tmp_path / "products" / "finance" / "prices" / "product.yml").write_text("engine: [")
    catalog_sync.main()
    assert run.governed == ["sales__orders"]
    assert catalog_sync.BUILDERS == {"orders": Engine.DUCKDB}


def test_an_app_that_fails_does_not_stop_the_dashboards_and_the_run_fails(
    catalog_sync: ModuleType, run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "apps" / "overview"
    app.mkdir(parents=True)
    (app / "app.yml").write_text("title: t\ndescription: d\ndomain: sales\nreads: [sales/gone]\n")
    published: list[SimpleNamespace] = []
    monkeypatch.setattr(
        catalog_sync.superset, "dashboards", lambda *_: [SimpleNamespace(slug="board")]
    )
    monkeypatch.setattr(catalog_sync, "publish_dashboard", lambda _api, b: published.append(b) or 0)
    assert catalog_sync.main() == 1
    assert [board.slug for board in published] == ["board"]
