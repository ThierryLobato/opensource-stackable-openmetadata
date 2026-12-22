"""The DAG the factory gives a product: what each task runs, as whom, and with which keys."""

import re
import shlex
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from conftest import a_product
from platform_doubles import DAG, Asset, BashOperator, KubernetesPodOperator

from vend.product import Engine

Factory = Callable[..., ModuleType]
TASKS = ("ingest", "dbt_bronze", "dbt_build", "contract_test")


def env(dag: DAG, task: str) -> dict[str, str]:
    return dag.tasks[task].made_with["env"]


def connections(dag: DAG, task: str) -> set[str]:
    """The Airflow connections a task's environment is filled from."""
    return set(re.findall(r"conn\.(\w+)\.", " ".join(env(dag, task).values())))


def reads(root: Path, domain: str, product: str, model: str) -> None:
    """Make the product's gold model read a model of another product."""
    [gold] = (root / "dbt" / "models" / domain / product / "gold").glob("*.sql")
    gold.write_text(gold.read_text() + f"\nLEFT JOIN {{{{ ref('{model}') }}}} USING (id)\n")


@pytest.fixture
def orders(product_factory: Factory, tmp_path: Path) -> DAG:
    a_product(tmp_path, "sales", "orders")
    return product_factory().sales__orders


def test_a_product_gets_the_four_tasks_in_order(orders: DAG) -> None:
    assert tuple(orders.tasks) == TASKS
    assert [orders.tasks[task].then for task in TASKS] == [
        ["dbt_bronze"],
        ["dbt_build"],
        ["contract_test"],
        [],
    ]
    assert orders.made_with["max_active_runs"] == 1
    assert orders.made_with["catchup"] is False
    assert orders.made_with["tags"] == ["domain:sales", "product:orders", "engine:duckdb"]


def test_a_task_gets_nothing_from_the_worker_but_where_things_are(
    product_factory: Factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIRFLOW__CORE__FERNET_KEY", "k")
    monkeypatch.setenv("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN", "postgresql://airflow")
    monkeypatch.setenv("OIDC_PLATFORM_ADMIN_SECRET", "k")
    monkeypatch.setenv("TRINO_HOST", "trino")
    a_product(tmp_path, "sales", "orders")
    dag = product_factory().sales__orders
    for task in TASKS:
        assert dag.tasks[task].made_with["append_env"] is False
        assert not {name for name in env(dag, task) if name.startswith(("AIRFLOW", "OIDC"))}
        assert env(dag, task)["TRINO_HOST"] == "trino"


def test_each_key_reaches_only_the_task_that_needs_it(orders: DAG) -> None:
    assert connections(orders, "ingest") == {"landing_sales_writer"}
    assert connections(orders, "dbt_bronze") == {"domain_sales", "landing_sales_reader"}
    assert connections(orders, "dbt_build") == {"domain_sales", "artifacts_sales"}
    assert connections(orders, "contract_test") == {"test_sales", "artifacts_sales"}
    assert "S3_SECRET_KEY" not in env(orders, "dbt_bronze")
    assert "LANDING_READ_KEY" not in env(orders, "dbt_build")


def test_no_task_is_given_anything_of_another_domain(
    product_factory: Factory, tmp_path: Path
) -> None:
    a_product(tmp_path, "sales", "orders")
    a_product(tmp_path, "finance", "prices")
    reads(tmp_path, "finance", "prices", "orders__fct_orders")
    dag = product_factory().finance__prices
    for task in TASKS:
        assert not {name for name in connections(dag, task) if "sales" in name}
        assert all("finance" in name for name in connections(dag, task))


@pytest.mark.parametrize(
    ("engine", "identity", "reads_landing_itself"),
    [
        (Engine.DUCKDB, "domain_sales", True),
        (Engine.SPARK, "domain_sales", True),
        (Engine.TRINO, "domain_sales", False),
        (Engine.POSTGRES, "warehouse_sales", False),
        (Engine.CLICKHOUSE, "clickhouse_sales", False),
    ],
)
def test_a_build_runs_as_the_domain_on_the_engine_of_the_product(
    product_factory: Factory,
    tmp_path: Path,
    engine: Engine,
    identity: str,
    reads_landing_itself: bool,
) -> None:
    a_product(tmp_path, "sales", "orders", engine)
    dag = product_factory().sales__orders
    assert connections(dag, "dbt_build") == {identity, "artifacts_sales"}
    assert ("landing_sales_reader" in connections(dag, "dbt_bronze")) is reads_landing_itself
    assert ("WAREHOUSE_PASSWORD" in env(dag, "dbt_bronze")) is (engine is Engine.POSTGRES)
    in_the_lake = engine.catalog == "lake"
    assert ("LAKE_CLIENT_SECRET" in env(dag, "dbt_bronze")) is in_the_lake
    assert ("CLICKHOUSE_PASSWORD" in env(dag, "dbt_bronze")) is (engine is Engine.CLICKHOUSE)
    command = dag.tasks["dbt_bronze"].made_with["bash_command"]
    assert command.startswith("TRINO_TOKEN=$(") is (engine is Engine.TRINO)
    assert f"--target {engine.value} " in command


def test_a_build_selects_the_layers_of_the_product_and_has_a_target_of_its_own(
    product_factory: Factory, tmp_path: Path
) -> None:
    product = a_product(tmp_path, "sales", "orders")
    factory = product_factory()
    words = shlex.split(factory.dbt_command(product, "duckdb", ("silver", "gold")))
    assert words[:2] == ["dbt", "build"]
    chosen = words[words.index("--select") + 1 : words.index("--indirect-selection")]
    assert chosen == ["path:models/sales/orders/silver", "path:models/sales/orders/gold"]
    assert words[words.index("--indirect-selection") + 1] == "buildable"
    assert Path(words[words.index("--target-path") + 1]) == (
        tmp_path / "target" / "sales__orders" / "duckdb"
    )


def test_what_a_source_says_cannot_become_a_command(
    product_factory: Factory, tmp_path: Path
) -> None:
    product = a_product(tmp_path, "sales", "orders")
    product.spec.source.params["since"] = "2026-01-01; rm -rf / $(whoami)"
    words = shlex.split(product_factory().ingest_command(product))
    assert words[-2:] == ["--param", "since=2026-01-01; rm -rf / $(whoami)"]
    assert words[2:8] == [
        "--domain",
        "sales",
        "--product",
        "orders",
        "--base-url",
        "https://example.test/api",
    ]
    assert words[8:10] == ["--resource", "orders"]


@pytest.mark.parametrize("engine", list(Engine))
def test_a_contract_is_tested_on_the_engine_that_built_the_product(
    product_factory: Factory, tmp_path: Path, engine: Engine
) -> None:
    product = a_product(tmp_path, "sales", "orders", engine)
    factory = product_factory()
    words = shlex.split(factory.contract_command(product))
    assert words[2:5] == [str(product.contract_path), engine.value, "sales__gold"]
    assert Path(words[5]).parts[-2:] == ("sales__orders", "contract_test.json")
    given = connections(factory.sales__orders, "contract_test")
    own = {Engine.POSTGRES: "test_sales__warehouse", Engine.CLICKHOUSE: "test_sales__clickhouse"}
    assert given == {own.get(engine, "test_sales"), "artifacts_sales"}


def test_artifacts_are_left_also_when_the_command_failed_and_its_outcome_stands(
    product_factory: Factory, tmp_path: Path
) -> None:
    product = a_product(tmp_path, "sales", "orders")
    command = product_factory().publishing(
        product, tmp_path / "out", "/duckdb", "manifest.json", after="dbt build"
    )
    assert command.startswith("dbt build; status=$?; python ")
    assert command.endswith("manifest.json && exit $status")
    assert "sales/orders/duckdb" in command


def test_people_see_and_start_only_the_dags_of_their_own_domain(orders: DAG) -> None:
    assert orders.made_with["access_control"] == {
        "domain-sales-owner": {"DAGs": {"can_read", "can_edit"}, "DAG Runs": {"can_create"}},
        "domain-sales-consumer": {"DAGs": {"can_read"}},
    }


def test_a_product_runs_on_its_schedule_and_says_when_it_passed_its_contract(
    orders: DAG,
) -> None:
    assert orders.made_with["schedule"] is None
    assert orders.tasks["contract_test"].made_with["outlets"] == [Asset("product/sales/orders")]
    assert all("outlets" not in orders.tasks[task].made_with for task in TASKS[:3])
    assert orders.tasks["dbt_build"].made_with["retries"] == 1


def test_a_product_that_reads_another_starts_when_that_one_passed_and_waits_for_its_right(
    product_factory: Factory, tmp_path: Path
) -> None:
    a_product(tmp_path, "sales", "orders")
    a_product(tmp_path, "sales", "menu")
    a_product(tmp_path, "finance", "prices")
    reads(tmp_path, "sales", "menu", "orders__fct_orders")
    reads(tmp_path, "finance", "prices", "orders__fct_orders")
    factory = product_factory()
    for dag in (factory.sales__menu, factory.finance__prices):
        assert dag.made_with["schedule"] == [Asset("product/sales/orders")]
    # Only a reader in another domain waits for a round of the access sync.
    assert factory.sales__menu.tasks["dbt_build"].made_with["retries"] == 1
    assert factory.finance__prices.tasks["dbt_build"].made_with["retries"] == 3


def test_a_product_that_does_not_load_takes_no_other_dag_down_but_that_of_its_readers(
    product_factory: Factory, tmp_path: Path
) -> None:
    a_product(tmp_path, "sales", "orders")
    a_product(tmp_path, "sales", "menu")
    a_product(tmp_path, "finance", "prices")
    reads(tmp_path, "finance", "prices", "orders__fct_orders")
    (tmp_path / "products" / "sales" / "orders" / "product.yml").write_text("engine: [")
    factory = product_factory()
    assert isinstance(factory.sales__menu, DAG)
    assert not hasattr(factory, "sales__orders")
    assert not hasattr(factory, "finance__prices")


ON_KUBERNETES = {"PRODUCT_TASK_TEMPLATE": "/opt/product-task/pod.yaml"}


def secrets(dag: DAG, task: str) -> dict[str, tuple[str, str]]:
    """Variable to the Secret and the key in it that fill it, of a task in a pod."""
    given = dag.tasks[task].made_with["secrets"]
    assert {one.deploy_type for one in given} == {"env"}
    return {one.deploy_target: (one.secret, one.key) for one in given}


@pytest.mark.parametrize("engine", list(Engine))
def test_on_kubernetes_a_pod_gets_the_secrets_of_its_own_domain_and_no_template(
    product_factory: Factory, tmp_path: Path, engine: Engine
) -> None:
    a_product(tmp_path, "sales", "orders", engine)
    dag = product_factory(**ON_KUBERNETES).sales__orders
    store = {Engine.POSTGRES: "warehouse", Engine.CLICKHOUSE: "clickhouse"}.get(engine)
    build = store or "domain"
    test = f"identity-test-sales--{store}" if store else "identity-test-sales"
    itself = engine in (Engine.DUCKDB, Engine.SPARK)
    expected = {
        "ingest": {"identity-landing-sales-writer"},
        "dbt_bronze": {f"identity-{build}-sales"}
        | ({"identity-landing-sales-reader"} if itself else set()),
        "dbt_build": {f"identity-{build}-sales", "identity-artifacts-sales"},
        "contract_test": {test, "identity-artifacts-sales"},
    }
    for task in TASKS:
        assert isinstance(dag.tasks[task], KubernetesPodOperator)
        assert {secret for secret, _ in secrets(dag, task).values()} == expected[task]
        assert "conn." not in str(dag.tasks[task].made_with)


def test_on_kubernetes_a_pod_runs_the_command_of_compose_with_the_same_keys(
    product_factory: Factory, tmp_path: Path
) -> None:
    a_product(tmp_path, "sales", "orders", Engine.POSTGRES)
    here = product_factory().sales__orders
    there = product_factory(**ON_KUBERNETES).sales__orders
    for task in TASKS:
        assert isinstance(here.tasks[task], BashOperator)
        assert there.tasks[task].made_with["cmds"] == ["bash", "-c"]
        assert there.tasks[task].made_with["arguments"] == [
            here.tasks[task].made_with["bash_command"]
        ]
        assert there.tasks[task].then == here.tasks[task].then
        assert there.tasks[task].made_with.get("retries") == here.tasks[task].made_with.get(
            "retries"
        )
        filled = {name for name, value in env(here, task).items() if "conn." in value}
        # Where the warehouse is, is no secret: the template of the pod says it.
        assert set(secrets(there, task)) == filled - {"WAREHOUSE_HOST"}
    assert secrets(there, "dbt_build")["WAREHOUSE_PASSWORD"] == (
        "identity-warehouse-sales",
        "clientSecret",
    )
    assert secrets(there, "dbt_build")["ARTIFACTS_TOKEN"][1] == "session_token"


def test_on_kubernetes_a_pod_reaches_the_internet_and_the_warehouse_only_where_it_must(
    product_factory: Factory, tmp_path: Path
) -> None:
    a_product(tmp_path, "sales", "orders", Engine.POSTGRES)
    a_product(tmp_path, "sales", "items", Engine.CLICKHOUSE)
    a_product(tmp_path, "sales", "menu", Engine.DUCKDB)
    factory = product_factory(**ON_KUBERNETES)

    def reach(dag: DAG) -> dict[str, set[str]]:
        labels = {task: dag.tasks[task].made_with["labels"] for task in TASKS}
        return {
            task: {name.split("/")[1] for name in found if name.startswith("egress.platform/")}
            for task, found in labels.items()
        }

    for dag, store in ((factory.sales__orders, "warehouse"), (factory.sales__items, "clickhouse")):
        assert reach(dag) == {
            "ingest": {"internet"},
            "dbt_bronze": {store},
            "dbt_build": {store},
            "contract_test": {store},
        }
    assert reach(factory.sales__menu) == {task: set() for task in TASKS} | {"ingest": {"internet"}}


def test_on_kubernetes_a_pod_picks_a_group_only_where_the_cluster_does_not(
    product_factory: Factory, tmp_path: Path
) -> None:
    a_product(tmp_path, "sales", "orders")
    made = product_factory(**ON_KUBERNETES).sales__orders.tasks["ingest"].made_with
    assert made["security_context"] == {
        "runAsNonRoot": True,
        "seccompProfile": {"type": "RuntimeDefault"},
    }
    assert made["name"] == "sales--orders-ingest"
    grouped = product_factory(**ON_KUBERNETES, PRODUCT_TASK_FS_GROUP="1000").sales__orders
    assert grouped.tasks["ingest"].made_with["security_context"]["fsGroup"] == 1000
