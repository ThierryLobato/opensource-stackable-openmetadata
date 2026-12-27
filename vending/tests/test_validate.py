from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from vend import product, scaffold, semantic, validate
from vend.cli import app
from vend.product import Engine
from vend.validate import validate_apps, validate_product


def issues(repo: Path, product_dir: Path) -> list[str]:
    return validate_product(product_dir, repo / "dbt", lint=False)


def edit_yaml(path: Path, change: Callable[[dict], None]) -> None:
    document = yaml.safe_load(path.read_text())
    change(document)
    path.write_text(yaml.safe_dump(document))


def test_scaffolded_product_is_valid(repo: Path, product_dir: Path) -> None:
    assert issues(repo, product_dir) == []


def test_missing_contract_reported(repo: Path, product_dir: Path) -> None:
    (product_dir / "contract.odcs.yaml").unlink()
    assert any("missing file" in issue for issue in issues(repo, product_dir))


def test_invalid_product_file_reported(repo: Path, product_dir: Path) -> None:
    edit_yaml(product_dir / "product.yml", lambda d: d.update(engine="snowflake"))
    assert any(issue.startswith("engine") for issue in issues(repo, product_dir))


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d.update(apiVersion="v3.2.0"), "apiVersion"),
        (lambda d: d.update(domain="finance"), "contract domain"),
        (lambda d: d.update(name="invoices"), "contract name"),
        (lambda d: d.update(servers=[]), "no server named"),
        (lambda d: d["servers"][0].update(schema="sales__silver"), "schema sales__gold"),
        (lambda d: d.update(schema=[]), "no schema objects"),
        (lambda d: d["schema"][0].update(physicalName="fct_orders"), "must start with"),
        (lambda d: d["schema"][0].update(physicalName="orders__missing"), "no gold model"),
    ],
)
def test_contract_rules(
    repo: Path, product_dir: Path, change: Callable[[dict], None], expected: str
) -> None:
    edit_yaml(product_dir / "contract.odcs.yaml", change)
    assert any(expected in issue for issue in issues(repo, product_dir))


def test_missing_layer_directory_reported(repo: Path, product_dir: Path) -> None:
    silver = repo / "dbt" / "models" / "sales" / "orders" / "silver"
    for model in silver.iterdir():
        model.unlink()
    silver.rmdir()
    assert any("models/sales/orders/silver" in issue for issue in issues(repo, product_dir))


def test_gold_model_must_mention_contract_columns(repo: Path, product_dir: Path) -> None:
    gold = repo / "dbt" / "models" / "sales" / "orders" / "gold" / "orders__fct_orders.sql"
    gold.write_text("SELECT order_total FROM {{ ref('orders__orders') }}\n")
    assert any(
        "contract columns ['id', '_loaded_at']" in issue for issue in issues(repo, product_dir)
    )


def test_invalid_directory_name_reported(repo: Path, product_dir: Path) -> None:
    renamed = product_dir.with_name("Orders")
    product_dir.rename(renamed)
    assert any("lowercase snake_case" in issue for issue in issues(repo, renamed))


@pytest.mark.parametrize("engine", list(Engine))
def test_scaffold_of_every_engine_is_valid(tmp_path: Path, engine: Engine) -> None:
    request = scaffold.ScaffoldRequest(
        "sales", "stores", "https://example.test", ["stores"], "id", engine
    )
    scaffold.create(request, tmp_path)
    product_dir = tmp_path / "products" / "sales" / "stores"
    assert issues(tmp_path, product_dir) == []


def test_python_gold_model_satisfies_contract_table(repo: Path, product_dir: Path) -> None:
    gold = repo / "dbt" / "models" / "sales" / "orders" / "gold"
    (gold / "orders__fct_orders.sql").rename(gold / "orders__fct_orders.py")
    assert issues(repo, product_dir) == []


def test_column_without_classification_reported(repo: Path, product_dir: Path) -> None:
    def drop(contract: dict) -> None:
        del contract["schema"][0]["properties"][0]["classification"]

    edit_yaml(product_dir / "contract.odcs.yaml", drop)
    assert any("needs a classification" in issue for issue in issues(repo, product_dir))


def test_unknown_classification_reported(repo: Path, product_dir: Path) -> None:
    def change(contract: dict) -> None:
        contract["schema"][0]["properties"][0]["classification"] = "secret"

    edit_yaml(product_dir / "contract.odcs.yaml", change)
    assert any("needs a classification" in issue for issue in issues(repo, product_dir))


def test_row_filter_on_unknown_column_reported(repo: Path, product_dir: Path) -> None:
    def add(contract: dict) -> None:
        contract["schema"][0]["customProperties"] = [{"property": "rowFilter", "value": "nope"}]

    edit_yaml(product_dir / "contract.odcs.yaml", add)
    assert any("filters rows on 'nope'" in issue for issue in issues(repo, product_dir))


def test_a_misspelt_row_filter_is_refused_and_not_dropped(repo: Path, product_dir: Path) -> None:
    for name in ("rowfilter", "row_filter", "RowFilter", "anythingElse"):

        def add(contract: dict, name: str = name) -> None:
            column = contract["schema"][0]["properties"][0]["name"]
            contract["schema"][0]["customProperties"] = [{"property": name, "value": column}]

        edit_yaml(product_dir / "contract.odcs.yaml", add)
        found = issues(repo, product_dir)
        assert any(f"custom property '{name}'" in issue for issue in found), name


def test_row_filter_on_contract_column_accepted(repo: Path, product_dir: Path) -> None:
    def add(contract: dict) -> None:
        column = contract["schema"][0]["properties"][0]["name"]
        contract["schema"][0]["customProperties"] = [{"property": "rowFilter", "value": column}]

    edit_yaml(product_dir / "contract.odcs.yaml", add)
    assert issues(repo, product_dir) == []


def test_domain_unknown_to_identity_provider_reported(repo: Path, product_dir: Path) -> None:
    domain = product_dir.parent.name
    known = validate_product(product_dir, repo / "dbt", lint=False, domains={domain})
    unknown = validate_product(product_dir, repo / "dbt", lint=False, domains={"other"})
    assert known == []
    assert any("does not exist in the identity provider" in issue for issue in unknown)


def test_contract_rule_on_other_schema_reported(repo: Path, product_dir: Path) -> None:
    def add(contract: dict) -> None:
        contract["schema"][0]["quality"] = [
            {"type": "sql", "query": "SELECT COUNT(*) FROM lake.finance__gold.ledger"}
        ]

    edit_yaml(product_dir / "contract.odcs.yaml", add)
    assert any("mentions finance__gold" in issue for issue in issues(repo, product_dir))


@pytest.mark.parametrize("path", ["finance/ledger", "sales/customers", "orders"])
def test_reading_outside_own_landing_zone_reported(
    repo: Path, product_dir: Path, path: str
) -> None:
    sources = repo / "dbt" / "models" / "sales" / "orders" / "sources.yml"
    sources.write_text(sources.read_text().replace("/sales/orders/", f"/{path}/"))
    assert any("only its own part of the landing zone" in i for i in issues(repo, product_dir))


def test_contract_promise_without_dbt_test_reported(repo: Path, product_dir: Path) -> None:
    schema = repo / "dbt" / "models" / "sales" / "orders" / "schema.yml"
    schema.write_text(schema.read_text().replace("data_tests: [not_null, unique]", ""))
    found = issues(repo, product_dir)
    assert any("no not_null and unique test on orders__fct_orders.id" in issue for issue in found)


def test_star_in_gold_needs_a_draft_contract(repo: Path, product_dir: Path) -> None:
    edit_yaml(product_dir / "contract.odcs.yaml", lambda c: c.update(status="active"))
    assert any("selects *" in issue for issue in issues(repo, product_dir))


def reader_of_orders(repo: Path, product: str, domain: str, engine: Engine, model: str) -> Path:
    request = scaffold.ScaffoldRequest(
        domain=domain,
        product=product,
        base_url="https://example.test/api",
        resources=["rows"],
        key="id",
        engine=engine,
    )
    scaffold.create(request, repo)
    gold = repo / "dbt" / "models" / domain / product / "gold" / f"{product}__fct_rows.sql"
    gold.write_text(f"SELECT id, _loaded_at FROM {{{{ ref('{model}') }}}}\n")
    return repo / "products" / domain / product


def test_reading_another_product_means_reading_its_contract(repo: Path) -> None:
    reader = reader_of_orders(repo, "margins", "sales", Engine.DUCKDB, "orders__orders")
    assert any("read a table of its contract" in issue for issue in issues(repo, reader))
    reader = reader_of_orders(repo, "returns", "sales", Engine.DUCKDB, "orders__fct_orders")
    assert issues(repo, reader) == []


@pytest.mark.parametrize("domain", ["sales", "finance"])
def test_another_product_is_read_where_the_engine_stores(repo: Path, domain: str) -> None:
    # The orders of the fixture are built by DuckDB, so they are in the lake.
    for engine in (Engine.DUCKDB, Engine.TRINO, Engine.SPARK):
        reader = reader_of_orders(repo, f"on_{engine.value}", domain, engine, "orders__fct_orders")
        assert issues(repo, reader) == []
    for engine, store in ((Engine.POSTGRES, "warehouse"), (Engine.CLICKHOUSE, "clickhouse")):
        reader = reader_of_orders(repo, f"on_{engine.value}", domain, engine, "orders__fct_orders")
        assert any(
            f"a product on {engine.value} reads other products only in the {store}" in issue
            for issue in issues(repo, reader)
        )


def test_count_star_is_not_a_star_select(repo: Path, product_dir: Path) -> None:
    edit_yaml(product_dir / "contract.odcs.yaml", lambda c: c.update(status="active"))
    gold = repo / "dbt" / "models" / "sales" / "orders" / "gold" / "orders__fct_orders.sql"
    gold.write_text(
        "SELECT id, COUNT(*) AS _loaded_at FROM {{ ref('orders__orders') }} GROUP BY id\n"
    )
    assert not any("selects *" in issue for issue in issues(repo, product_dir))


def test_contract_past_draft_tells_consumers_what_they_need(repo: Path, product_dir: Path) -> None:
    edit_yaml(product_dir / "contract.odcs.yaml", lambda c: c.update(status="active"))
    found = [issue for issue in issues(repo, product_dir) if "past draft needs" in issue]
    assert len(found) == 1
    for wanted in ("description.limitations", "support", "customProperties.exampleQuery"):
        assert wanted in found[0]


def test_app_reads_only_active_contracts(repo: Path, product_dir: Path) -> None:
    app = repo / "apps" / "overview"
    app.mkdir(parents=True)
    (app / "app.yml").write_text("reads:\n  - sales/orders\n  - sales/ghosts\n")
    found = validate_apps(repo)["overview"]
    assert any("status draft" in issue for issue in found)
    assert any("sales/ghosts, which is not a valid product" in issue for issue in found)
    edit_yaml(product_dir / "contract.odcs.yaml", lambda c: c.update(status="active"))
    assert not any("sales/orders" in issue for issue in validate_apps(repo)["overview"])


def test_yaml_alias_in_contract_reported(repo: Path, product_dir: Path) -> None:
    def repeat_a_column(contract: dict) -> None:
        columns = contract["schema"][0]["properties"]
        columns.append(columns[0])

    edit_yaml(product_dir / "contract.odcs.yaml", repeat_a_column)
    assert any("anchor or alias" in issue for issue in issues(repo, product_dir))


def test_a_model_named_as_a_table_being_built_is_refused(repo: Path, product_dir: Path) -> None:
    gold = repo / "dbt" / "models" / "sales" / "orders" / "gold"
    (gold / "orders__fct_orders__dbt_tmp.sql").write_text("SELECT 1 AS one\n")
    assert any("while it is built" in issue for issue in issues(repo, product_dir))


def test_the_macro_and_the_syncs_agree_on_the_name_of_a_table_being_built() -> None:
    root = Path(__file__).resolve().parents[2]
    from vend import naming

    assert naming.is_being_built("orders__fct_orders" + naming.BUILDING)
    assert naming.is_being_built("orders__fct_orders__dbt_backup")
    assert not naming.is_being_built("orders__fct_orders")
    assert f"~ '{naming.BUILDING}'" in (root / "dbt" / "macros" / "iceberg_table.sql").read_text()
    assert "naming.is_being_built" in (root / "platform" / "access" / "sync.py").read_text()
    assert "naming.BUILDING" in (root / "platform" / "catalog" / "sync.py").read_text()


def test_checking_every_product_reads_each_one_once(
    repo: Path, request_orders: scaffold.ScaffoldRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    scaffold.create(replace(request_orders, product="stores", resources=["stores"]), repo)
    scaffold.create(replace(request_orders, product="menu", resources=["menu"]), repo)
    (repo / "products" / "sales" / "menu" / "contract.odcs.yaml").unlink()
    before = CliRunner().invoke(app, ["validate", "--root", str(repo), "--no-lint"])
    read: Counter[str] = Counter()

    def counted(name: str, real: Callable) -> Callable:
        def call(subject: object) -> object:
            read[f"{name} {getattr(subject, 'name', subject)}"] += 1
            return real(subject)

        return call

    load_product = counted("product", product.load_product)
    for module in (product, validate):
        monkeypatch.setattr(module, "load_product", load_product)
    monkeypatch.setattr(semantic, "_valid", counted("model", semantic._valid))
    after = CliRunner().invoke(app, ["validate", "--root", str(repo), "--no-lint"])

    assert after.output == before.output
    assert "2 of 3 products valid" in after.output
    assert "FAIL  sales/menu\n      missing file: " in after.output
    # The broken one is read again where it is checked, for what is wrong with it.
    assert read == {
        "product orders": 1,
        "product stores": 1,
        "product menu": 3,
        "model orders": 1,
        "model stores": 1,
    }
