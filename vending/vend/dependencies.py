"""Which products a product reads, derived from the dbt refs in its models.

Model names start with `<product>__`, so a ref to a model with another prefix is a
read of another product. Nothing has to be declared in product.yml.
"""

import re
from pathlib import Path

from vend import naming
from vend.product import Product

_REF = re.compile(r"""\bref\(\s*['"]([A-Za-z0-9_]+)['"]\s*\)""")


def referenced_models(product: Product, dbt_dir: Path) -> set[str]:
    models = dbt_dir / product.model_path
    files = [*models.rglob("*.sql"), *models.rglob("*.py")]
    return {name for file in files for name in _REF.findall(file.read_text())}


def foreign_refs(product: Product, dbt_dir: Path) -> dict[str, str]:
    """Map every referenced model of another product to that product's name."""
    return {
        model: model.split(naming.SEPARATOR, 1)[0]
        for model in referenced_models(product, dbt_dir)
        if not model.startswith(naming.model_name(product.name, ""))
    }


def missing_upstream(product: Product, products: list[Product], dbt_dir: Path) -> list[str]:
    """Products this one reads that are not among the given ones."""
    known = {candidate.name for candidate in products}
    return sorted(set(foreign_refs(product, dbt_dir).values()) - known)


def upstream_products(product: Product, products: list[Product], dbt_dir: Path) -> list[Product]:
    by_name = {candidate.name: candidate for candidate in products}
    names = sorted(set(foreign_refs(product, dbt_dir).values()))
    return [by_name[name] for name in names if name in by_name]


def find_cycle(product: Product, products: list[Product], dbt_dir: Path) -> list[str] | None:
    """Return the chain of products that leads from this product back to itself."""

    def walk(current: Product, path: list[str]) -> list[str] | None:
        for upstream in upstream_products(current, products, dbt_dir):
            if upstream.name == product.name:
                return [*path, upstream.name]
            if upstream.name in path:
                continue
            found = walk(upstream, [*path, upstream.name])
            if found:
                return found
        return None

    return walk(product, [product.name])
