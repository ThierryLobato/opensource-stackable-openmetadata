from pathlib import Path

import yaml

from vend import policy


def test_classifications_follow_the_contract(repo: Path, product_dir: Path) -> None:
    classified = policy.column_classifications(repo / "products")
    domain, product = product_dir.parent.name, product_dir.name
    tables = classified[f"{domain}__gold"]
    assert all(table.startswith(f"{product}__") for table in tables)
    assert set(next(iter(tables.values())).values()) == {"internal"}


def test_row_filters_follow_the_contract(repo: Path, product_dir: Path) -> None:
    assert policy.row_filters(repo / "products") == {}
    contract = product_dir / "contract.odcs.yaml"
    document = yaml.safe_load(contract.read_text())
    table = document["schema"][0]
    column = table["properties"][0]["name"]
    table["customProperties"] = [{"property": "rowFilter", "value": column}]
    contract.write_text(yaml.safe_dump(document))
    schema = f"{product_dir.parent.name}__gold"
    assert policy.row_filters(repo / "products") == {schema: {table["physicalName"]: column}}


def test_product_that_does_not_load_is_reported_as_broken(repo: Path, product_dir: Path) -> None:
    assert policy.broken_products(repo / "products") == {}
    (product_dir / "product.yml").write_text("engine: snowflake\n")
    schema = f"{product_dir.parent.name}__gold"
    assert policy.broken_products(repo / "products") == {schema: [f"{product_dir.name}__"]}
    assert policy.row_filters(repo / "products") == {}
