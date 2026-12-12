from pathlib import Path

from vend import policy


def test_classifications_follow_the_contract(repo: Path, product_dir: Path) -> None:
    classified = policy.column_classifications(repo / "products")
    domain, product = product_dir.parent.name, product_dir.name
    tables = classified[f"{domain}__gold"]
    assert all(table.startswith(f"{product}__") for table in tables)
    assert set(next(iter(tables.values())).values()) == {"internal"}
