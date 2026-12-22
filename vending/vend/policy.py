"""What the contracts say about who may see which column, as data for the query engine."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from vend import naming
from vend.contract import CLASSIFICATIONS, MASKED_CLASSIFICATIONS, ContractObject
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


@dataclass(frozen=True)
class GoldTable:
    domain: str
    schema: str
    table: str
    # Where it is stored: the lake, the warehouse or ClickHouse.
    store: str
    # The groups of the identity provider that together give all its columns and rows.
    whole: frozenset[str]
    # False when the policy engine would hide part of it from everyone; a copy read whole
    # would then show what no group gives, so nobody reads it directly.
    shareable: bool = True


def whole_table_groups(domain: str, classified: dict[str, str], row_filter: str | None) -> set[str]:
    """The groups someone needs to see every column and every row of a table."""
    groups = {f"domain-{domain}-consumer"}
    groups |= {
        f"domain-{domain}-{level}"
        for level in classified.values()
        if level in MASKED_CLASSIFICATIONS
    }
    if row_filter:
        groups.add(f"domain-{domain}-{row_filter}-all")
    return groups


def shareable(obj: ContractObject) -> bool:
    """Whether every column and the row filter mean to the policy engine what they say.

    A column without a classification it knows is masked for everyone, so no group gives
    the whole table, and a filter on a column the table lacks fails a consumer's queries.
    Such a table is read directly by nobody until its contract is put right.
    """
    columns = {column.name for column in obj.properties}
    return all(column.classification in CLASSIFICATIONS for column in obj.properties) and (
        obj.row_filter is None or obj.row_filter in columns
    )


def gold_tables(products_dir: Path) -> list[GoldTable]:
    """Every table a contract offers, with what it takes to read it whole."""
    return [
        GoldTable(
            product.domain,
            product.schema("gold"),
            obj.table,
            product.spec.engine.catalog,
            frozenset(
                whole_table_groups(
                    product.domain,
                    {c.name: c.classification for c in obj.properties if c.classification},
                    obj.row_filter,
                )
            ),
            shareable(obj),
        )
        for product in load_valid_products(products_dir)
        for obj in product.contract.objects
    ]


def direct_readers(table: GoldTable, groups_of: dict[str, set[str]]) -> set[str]:
    """The other domains that may read a table straight from where it is stored.

    Read that way a table comes whole: nothing masks a column or leaves out a row. So a
    domain reads it only when its pipeline identity, as given here per domain, holds every
    group that would show it the whole table through the policy engine as well.
    """
    if not table.shareable:
        return set()
    return {
        domain
        for domain, groups in groups_of.items()
        if domain != table.domain and table.whole <= groups
    }


Share = tuple[str, str, str, str]
# A right as where it lives sees it, such as schema, table and who holds it.
Right = tuple[str, ...]

# How a grant to everyone is named where rights are read; no role can carry this name.
EVERYONE = "public"
# The platform's own readers of gold in the warehouse and in ClickHouse, by the same names in
# both: people through Trino, and the catalog.
STORE_READERS = frozenset({"trino_reader", "catalog_reader"})


def outsider(schema: str, role: str) -> bool:
    """Whether a right in a gold schema of either is one the access sync decides on.

    Everyone but the domain that owns the schema, its contract test and the platform's
    readers: another domain's role, a role nobody knows, and everyone at once.
    """
    domain = schema.removesuffix(naming.SEPARATOR + "gold")
    return role not in STORE_READERS | {f"domain_{domain}", f"test_{domain}"}


def shares(tables: list[GoldTable], groups_of: dict[str, set[str]]) -> set[Share]:
    """Store, schema, table and reading domain of every direct read that may exist."""
    return {
        (table.store, table.schema, table.table, domain)
        for table in tables
        for domain in direct_readers(table, groups_of)
    }


def reconcile(
    held: set[Right], wanted: set[Right], withdraw: bool
) -> tuple[set[Right], set[Right]]:
    """What to give and what to take away so that exactly the wanted rights remain.

    `held` is read from where the rights live, not from the contracts, so a right on a
    table that no contract offers any more is taken away too.
    """
    return wanted - held, (held - wanted) if withdraw else set()
