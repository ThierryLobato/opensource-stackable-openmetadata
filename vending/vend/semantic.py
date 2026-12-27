"""The meaning of a product's gold tables: metrics, dimensions and joins.

A product may carry `semantic.ossie.yaml` beside its contract, in the Apache Ossie
format. The contract stays the place where columns are defined; this file only says
what they mean, so every field in it is a column of a contract.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import sqlglot
import yaml
from jsonschema import Draft202012Validator
from sqlglot import expressions as sql
from sqlglot.errors import SqlglotError

from vend import naming
from vend.contract import ContractObject
from vend.product import Product

SEMANTIC_FILE = "semantic.ossie.yaml"
_VALIDATOR = Draft202012Validator(
    json.loads((Path(__file__).parent / "schemas" / "ossie-schema.json").read_text())
)


@dataclass(frozen=True)
class Metric:
    """One metric, with the table it is computed on when it belongs to one table."""

    name: str
    expression: str
    description: str | None
    table: str | None
    product: Product


def model_name(product: Product) -> str:
    return f"{product.domain}{naming.SEPARATOR}{product.name}"


def table_address(product: Product, table: ContractObject) -> str:
    return f"{product.spec.engine.catalog}.{product.schema('gold')}.{table.table}"


def load(product: Product) -> dict | None:
    path = product.directory / SEMANTIC_FILE
    return yaml.safe_load(path.read_text()) if path.exists() else None


def _source(dataset: dict) -> str:
    source = dataset["source"]
    return source if isinstance(source, str) else ".".join(source["identifier"])


def _expression(holder: dict, what: str) -> tuple[str | None, list[str]]:
    expression = holder["expression"]
    if "nonportable_dialects" in expression:
        return None, [f"{what} has an expression for one dialect; write it once, as sql"]
    return expression["sql"], []


def _columns(expression: str, what: str) -> tuple[list[sql.Column], bool, list[str]]:
    try:
        tree = sqlglot.parse_one(expression)
    except SqlglotError:
        return [], False, [f"{what}: '{expression}' is not an SQL expression"]
    return list(tree.find_all(sql.Column)), tree.find(sql.AggFunc) is not None, []


def _dataset_issues(
    dataset: dict, own: bool, columns: set[str], table: str
) -> tuple[set[str], list[str]]:
    name = dataset["name"]
    issues = []
    if name != table:
        issues.append(f"dataset {name} must be named after its table, {table}")
    fields: set[str] = set()
    for field in dataset.get("fields", []):
        expression, problems = _expression(field, f"field {name}.{field['name']}")
        issues += problems
        if expression is None:
            continue
        if expression != field["name"] or expression not in columns:
            issues.append(
                f"field {name}.{field['name']} must be a column of {table} in the contract, "
                "under its own name; a calculation belongs in the gold model"
            )
        fields.add(field["name"])
    for key in dataset.get("primary_key", []):
        if key not in fields:
            issues.append(f"primary key {key} of dataset {name} is not one of its fields")
    if not own and dataset.get("metrics"):
        issues.append(
            f"dataset {name} belongs to another product; a metric is defined where its data is"
        )
    for metric in dataset.get("metrics", []) if own else []:
        what = f"metric {metric['name']}"
        expression, problems = _expression(metric, what)
        issues += problems
        if expression is None:
            continue
        used, aggregates, problems = _columns(expression, what)
        issues += problems
        if not problems and not aggregates:
            issues.append(f"{what} must aggregate, for example SUM(...)")
        issues += [
            f"{what} uses {column.name}, which is not a field of dataset {name}"
            for column in used
            if column.table or column.name not in fields
        ]
    return fields, issues


def _model_metric_issues(metric: dict, fields: dict[str, set[str]]) -> list[str]:
    what = f"metric {metric['name']}"
    expression, issues = _expression(metric, what)
    if expression is None:
        return issues
    used, aggregates, problems = _columns(expression, what)
    issues += problems
    if not problems and not aggregates:
        issues.append(f"{what} must aggregate, for example SUM(...)")
    for column in used:
        if column.name not in fields.get(column.table, set()):
            issues.append(
                f"{what} uses {column.sql()}, which is not a field of a dataset in this "
                "model; write dataset.field"
            )
    return issues


def _relationship_issues(relationship: dict, fields: dict[str, set[str]]) -> list[str]:
    name = relationship["name"]
    issues = []
    for side in ("from", "to"):
        dataset = relationship[side]
        if dataset not in fields:
            issues.append(f"relationship {name} joins {dataset}, which is not a dataset here")
            continue
        issues += [
            f"relationship {name} joins on {dataset}.{column}, which is not a field"
            for column in relationship[f"{side}_columns"]
            if column not in fields[dataset]
        ]
    if len(relationship["from_columns"]) != len(relationship["to_columns"]):
        issues.append(f"relationship {name} needs as many columns on one side as the other")
    return issues


def _metric_names(model: dict) -> list[str]:
    names = [metric["name"] for metric in model.get("metrics", [])]
    for dataset in model.get("datasets", []):
        names += [metric["name"] for metric in dataset.get("metrics", [])]
    return names


def _valid(product: Product) -> dict | None:
    """The model of a product, or None when it has none or it does not fit the format."""
    try:
        model = load(product)
    except yaml.YAMLError:
        return None
    return model if model is not None and _VALIDATOR.is_valid(model) else None


def defined_metrics(products: list[Product]) -> dict[Path, list[str]]:
    """Product directory to the names of the metrics its valid model defines."""
    return {product.directory: _metric_names(_valid(product) or {}) for product in products}


def semantic_issues(
    product: Product, products: list[Product], defined: dict[Path, list[str]] | None = None
) -> list[str]:
    """Every problem in the product's semantic model; none when it has no model.

    `defined` is what `defined_metrics` gives for the products, read once for many calls.
    """
    try:
        model = load(product)
    except yaml.YAMLError as error:
        return [f"{SEMANTIC_FILE} is not YAML: {error}"]
    if model is None:
        return []
    errors = sorted(_VALIDATOR.iter_errors(model), key=lambda e: list(e.absolute_path))
    if errors:
        return [
            f"{SEMANTIC_FILE}: {'/'.join(str(p) for p in e.absolute_path) or 'document'}: "
            f"{e.message}"
            for e in errors
        ]
    issues = []
    if model["name"] != model_name(product):
        issues.append(f"{SEMANTIC_FILE}: the model must be named {model_name(product)}")
    tables = {
        table_address(owner, table): (owner, table)
        for owner in [product, *(p for p in products if p.directory != product.directory)]
        for table in owner.contract.objects
    }
    fields: dict[str, set[str]] = {}
    owns_one = False
    for dataset in model["datasets"]:
        source = _source(dataset)
        if source not in tables:
            issues.append(
                f"dataset {dataset['name']} reads {source}, which is not a gold table in a contract"
            )
            continue
        owner, table = tables[source]
        own = owner.directory == product.directory
        owns_one = owns_one or own
        if not own and owner.contract.is_draft:
            issues.append(
                f"dataset {dataset['name']} reads {owner.domain}/{owner.name}, whose "
                "contract is still a draft"
            )
        columns = {column.name for column in table.properties}
        fields[dataset["name"]], problems = _dataset_issues(dataset, own, columns, table.table)
        issues += problems
    if not owns_one:
        issues.append(f"{SEMANTIC_FILE} describes no table of this product")
    for relationship in model.get("relationships", []):
        issues += _relationship_issues(relationship, fields)
    for metric in model.get("metrics", []):
        issues += _model_metric_issues(metric, fields)
    names = _metric_names(model)
    issues += [
        f"metric {name} is defined twice" for name in sorted(set(names)) if names.count(name) > 1
    ]
    if defined is None:
        defined = defined_metrics(products)
    for other in products:
        if other.directory == product.directory:
            continue
        taken = set(defined.get(other.directory, ())) & set(names)
        issues += [
            f"metric {name} is also defined by {other.domain}/{other.name}; a metric has "
            "one definition"
            for name in sorted(taken)
        ]
    return issues


def metrics(product: Product) -> list[Metric]:
    """The metrics a valid model defines; none when the product has no valid model."""
    model = _valid(product)
    if model is None:
        return []
    found = [
        Metric(m["name"], m["expression"]["sql"], m.get("description"), None, product)
        for m in model.get("metrics", [])
        if "sql" in m["expression"]
    ]
    for dataset in model["datasets"]:
        found += [
            Metric(
                m["name"], m["expression"]["sql"], m.get("description"), _source(dataset), product
            )
            for m in dataset.get("metrics", [])
            if "sql" in m["expression"]
        ]
    return found
