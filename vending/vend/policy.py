"""What the contracts say about who may see which column, as data for the query engine."""

from pathlib import Path

from pydantic import ValidationError

from vend import naming
from vend.product import load_product, load_valid_products, product_directories

Classified = dict[str, dict[str, dict[str, str]]]
RowFilters = dict[str, dict[str, str]]
Broken = dict[str, list[str]]


def column_classifications(products_dir: Path) -> Classified:
    """Schema, table and column to classification, for every contract column.

    A column that is absent here is not part of any contract; the policy treats it
    as not meant for consumers.
    """
    classified: Classified = {}
    for product in load_valid_products(products_dir):
        tables = classified.setdefault(product.schema("gold"), {})
        for obj in product.contract.objects:
            tables[obj.table] = {
                column.name: column.classification
                for column in obj.properties
                if column.classification
            }
    return classified


def row_filters(products_dir: Path) -> RowFilters:
    """Schema and table to the column its rows are filtered on, where a contract names one."""
    filters: RowFilters = {}
    for product in load_valid_products(products_dir):
        for obj in product.contract.objects:
            if obj.row_filter:
                filters.setdefault(product.schema("gold"), {})[obj.table] = obj.row_filter
    return filters


def broken_products(products_dir: Path) -> Broken:
    """Gold schema to the table prefixes of products whose definition does not load.

    Such a product has no classifications and no row filter above, which would mask its
    columns but show all its rows. The policy shows consumers none of its rows instead.
    """
    broken: Broken = {}
    for directory in product_directories(products_dir):
        try:
            load_product(directory)
        except (ValidationError, FileNotFoundError):
            schema = naming.schema(directory.parent.name, "gold")
            broken.setdefault(schema, []).append(naming.model_name(directory.name, ""))
    return broken
