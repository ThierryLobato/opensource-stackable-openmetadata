"""What the contracts say about who may see which column, as data for the query engine."""

from pathlib import Path

from vend.product import load_valid_products

Classified = dict[str, dict[str, dict[str, str]]]
RowFilters = dict[str, dict[str, str]]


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
