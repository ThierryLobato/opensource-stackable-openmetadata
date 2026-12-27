"""Checks a product must pass before the platform will build it."""

import re
import shutil
import subprocess
from pathlib import Path

import yaml
from pydantic import ValidationError

from vend import dependencies, engine_tree, naming, semantic
from vend.contract import CLASSIFICATIONS, OBJECT_PROPERTIES, SUPPORTED_API_VERSION
from vend.product import Product, load_product, load_valid_products

CONTRACT_SERVER = "trino"
_LAYER_SCHEMA = re.compile(rf"\b[a-z][a-z0-9_]*{naming.SEPARATOR}(?:{'|'.join(naming.LAYERS)})\b")
_LANDING_BUCKET = "{{ env_var('LANDING_BUCKET') }}"
_LANDING_LOCATION = re.compile(r"s3a?://[^'\")\s]+")
# A YAML anchor or alias as a whole value, as in `- *id001` or `key: &id001`.
_YAML_REFERENCE = re.compile(r"(?m)(?::|-)\s+[&*][A-Za-z0-9_]+\s*$")
# A star that stands for columns, as in `SELECT *` or `, landed.*`; not the one in COUNT(*).
_SELECT_STAR = re.compile(r"(?:\bSELECT\s+(?:DISTINCT\s+)?|,\s*)(?:\w+\.)?\*", re.IGNORECASE)


def _format(error: ValidationError) -> list[str]:
    return [
        f"{'.'.join(str(part) for part in e['loc']) or 'file'}: {e['msg']}" for e in error.errors()
    ]


def _contract_issues(product: Product) -> list[str]:
    contract = product.contract
    issues = []
    if contract.api_version != SUPPORTED_API_VERSION:
        issues.append(
            f"contract apiVersion is {contract.api_version}; OpenMetadata only imports "
            f"{SUPPORTED_API_VERSION}"
        )
    if contract.kind != "DataContract":
        issues.append(f"contract kind is '{contract.kind}', expected 'DataContract'")
    if contract.domain != product.domain:
        issues.append(
            f"contract domain '{contract.domain}' does not match directory '{product.domain}'"
        )
    if contract.name != product.name:
        issues.append(f"contract name '{contract.name}' does not match directory '{product.name}'")
    if not contract.objects:
        issues.append("contract has no schema objects")
    if not contract.is_draft and contract.missing_for_consumers:
        issues.append(f"a contract past draft needs {', '.join(contract.missing_for_consumers)}")
    for obj in contract.objects:
        for custom in obj.custom_properties:
            if custom.property not in OBJECT_PROPERTIES:
                issues.append(
                    f"{obj.table} has the custom property '{custom.property}', which the "
                    f"platform does not read; known: {', '.join(sorted(OBJECT_PROPERTIES))}"
                )
        if obj.row_filter and obj.row_filter not in {column.name for column in obj.properties}:
            issues.append(
                f"{obj.table} filters rows on '{obj.row_filter}', which is not one of its columns"
            )
        for column in obj.properties:
            if column.classification not in CLASSIFICATIONS:
                issues.append(
                    f"column {obj.table}.{column.name} needs a classification, one of "
                    f"{', '.join(CLASSIFICATIONS)}"
                )

    server = contract.server(CONTRACT_SERVER)
    gold = product.schema("gold")
    catalog = product.spec.engine.catalog
    if server is None:
        issues.append(f"contract has no server named '{CONTRACT_SERVER}'")
    elif (server.type, server.catalog, server.schema_name) != ("trino", catalog, gold):
        issues.append(
            f"contract server '{CONTRACT_SERVER}' must be type trino, catalog {catalog}, "
            f"schema {gold}"
        )
    # The contract's quality rules are SQL the platform runs; they stay inside the product's
    # own gold schema. The policy engine refuses anything else, this says so before a run.
    text = product.contract_path.read_text()
    if _YAML_REFERENCE.search(text):
        issues.append(
            "contract uses a YAML anchor or alias; OpenMetadata cannot import those, "
            "write the value out"
        )
    foreign = sorted(set(_LAYER_SCHEMA.findall(text)) - {gold})
    if foreign:
        issues.append(
            f"contract mentions {', '.join(foreign)}; it may only refer to its own schema {gold}"
        )
    return issues


def _landing_issues(product: Product, dbt_dir: Path) -> list[str]:
    """A product reads the landing zone only where its own ingestion writes."""
    own = f"s3://<landing>/{naming.landing_path(product.domain, product.name)}/"
    issues = []
    models = dbt_dir / product.model_path
    for file in sorted(path for path in models.rglob("*") if path.is_file()):
        text = file.read_text().replace(_LANDING_BUCKET, "<landing>").replace("s3a://", "s3://")
        for location in _LANDING_LOCATION.findall(text):
            if not location.startswith(own):
                issues.append(
                    f"{file.relative_to(models).as_posix()} reads {location}; a product reads "
                    f"only its own part of the landing zone, {own}"
                )
    return issues


def _model_issues(product: Product, dbt_dir: Path) -> list[str]:
    models = dbt_dir / product.model_path
    issues = [
        f"missing model directory {product.model_path}/{layer}"
        for layer in naming.LAYERS
        if not (models / layer).is_dir()
    ]
    issues += [
        f"model {file.name} has '{naming.BUILDING_MARK}' in it, as a table has while it is built"
        for file in sorted(models.rglob("*"))
        if file.is_file() and naming.is_being_built(file.stem)
    ]
    prefix = naming.model_name(product.name, "")
    tested = _column_tests(models / "schema.yml")
    for obj in product.contract.objects:
        if not obj.table.startswith(prefix):
            issues.append(f"contract table '{obj.table}' must start with '{prefix}'")
            continue
        # What the contract promises fails the build, before the table is tested as others
        # see it.
        for column in obj.properties:
            wanted = [
                test
                for test, promised in (("not_null", column.required), ("unique", column.unique))
                if promised and test not in tested.get(obj.table, {}).get(column.name, ())
            ]
            if wanted:
                issues.append(
                    f"schema.yml has no {' and '.join(wanted)} test on {obj.table}.{column.name}, "
                    "which the contract promises"
                )
        gold = models / "gold"
        if (gold / f"{obj.table}.py").is_file():
            # A Python model builds its columns at run time; the contract test checks them.
            continue
        model = gold / f"{obj.table}.sql"
        if not model.is_file():
            issues.append(f"contract table '{obj.table}' has no gold model {obj.table}.sql or .py")
            continue
        sql = model.read_text()
        if _SELECT_STAR.search(sql):
            if not product.contract.is_draft:
                issues.append(
                    f"gold model {obj.table}.sql selects *; name the contract's columns, or "
                    "keep the contract's status at draft"
                )
            continue
        missing = [p.name for p in obj.properties if not re.search(rf"\b{p.name}\b", sql)]
        if missing:
            issues.append(f"gold model {obj.table}.sql does not mention contract columns {missing}")
    return issues


def _column_tests(schema_file: Path) -> dict[str, dict[str, list[str]]]:
    """Model and column to the names of the dbt tests on it."""
    if not schema_file.is_file():
        return {}
    models = (yaml.safe_load(schema_file.read_text()) or {}).get("models") or []
    return {
        model["name"]: {
            column["name"]: [
                test if isinstance(test, str) else next(iter(test))
                for test in column.get("data_tests", [])
            ]
            for column in model.get("columns", [])
        }
        for model in models
    }


def _dependency_issues(product: Product, products: list[Product], dbt_dir: Path) -> list[str]:
    issues = []
    same_name = [
        p.domain for p in products if p.name == product.name and p.domain != product.domain
    ]
    if same_name:
        issues.append(
            f"product name '{product.name}' is also used in domain {same_name[0]}; "
            "names must be unique because dbt model names are"
        )
    known = {p.name: p for p in products}
    for model in dependencies.unread_refs(product, dbt_dir):
        issues.append(
            f"{model} has a ref() the platform cannot follow; write ref('<model>') with "
            "one name between quotes"
        )
    foreign = dependencies.foreign_refs(product, dbt_dir)
    for model, owner in sorted(foreign.items()):
        if owner not in known:
            issues.append(f"ref('{model}') does not belong to any product")
            continue
        if model not in {obj.table for obj in known[owner].contract.objects}:
            issues.append(
                f"ref('{model}') reads inside product {owner}; read a table of its contract"
            )
        store = known[owner].spec.engine.catalog
        # A ref() resolves in the reader's own store, in its own domain as in another.
        if store != product.spec.engine.catalog:
            issues.append(
                f"ref('{model}') reads {owner} in the {store}; a product on "
                f"{product.spec.engine.value} reads other products only in the "
                f"{product.spec.engine.catalog}"
            )
    upstream = dependencies.upstream_products(product, products, dbt_dir)
    if upstream and product.spec.schedule:
        names = ", ".join(p.name for p in upstream)
        issues.append(
            f"schedule is set, but this product reads {names} and runs when those finish; "
            "remove the schedule"
        )
    cycle = dependencies.find_cycle(product, products, dbt_dir)
    if cycle:
        issues.append(f"products read each other in a circle: {' -> '.join(cycle)}")
    return issues


def _lint_issues(product: Product) -> list[str]:
    executable = shutil.which("datacontract")
    if executable is None:
        return ["datacontract CLI not found; install datacontract-cli or pass --no-lint"]
    result = subprocess.run(
        [executable, "lint", str(product.contract_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return []
    return [f"datacontract lint failed:\n{(result.stdout + result.stderr).strip()}"]


def validate_apps(root: Path, loaded: list[Product] | None = None) -> dict[str, list[str]]:
    """App to what is wrong with it: an app reads products whose contract is active."""
    if loaded is None:
        loaded = load_valid_products(root / "products")
    products = {f"{p.domain}/{p.name}": p for p in loaded}
    found = {}
    for definition in sorted((root / "apps").glob("*/app.yml")):
        issues = []
        for read in (yaml.safe_load(definition.read_text()) or {}).get("reads") or []:
            if read not in products:
                issues.append(f"reads {read}, which is not a valid product")
            elif products[read].contract.status != "active":
                issues.append(
                    f"reads {read}, whose contract has status "
                    f"{products[read].contract.status}; an app builds on active contracts"
                )
        found[definition.parent.name] = issues
    return found


def _loaded(directory: Path, products: list[Product] | None) -> Product:
    """The product among those already loaded; one that is not there is loaded for its error."""
    found = [product for product in products or [] if product.directory == directory]
    return found[0] if found else load_product(directory)


def engine_warnings(directory: Path, products: list[Product] | None = None) -> list[str]:
    """Where a product's engine differs from what its recorded answers lead to.

    Not a problem: the tree advises and the team decides. It is worth a line, because the
    answers no longer say why the product is on this engine.
    """
    try:
        product = _loaded(directory, products)
    except (FileNotFoundError, ValidationError):
        return []
    answers = product.spec.engine_choice
    if answers is None:
        return []
    engine = product.spec.engine
    advice = engine_tree.advise(answers)
    if advice.ruled_out[engine]:
        why = "; ".join(limit.when for limit in advice.ruled_out[engine])
        return [f"engine is {engine.value}, which the answers in engine_choice rule out: {why}"]
    if advice.engine in (None, engine):
        return []
    return [f"engine is {engine.value}; the answers in engine_choice call for {advice.engine}"]


def _engine_choice_issues(product: Product) -> list[str]:
    unknown = sorted(set(product.spec.engine_choice or {}) - set(engine_tree.KEYS))
    if not unknown:
        return []
    return [
        f"engine_choice has no question named {', '.join(unknown)}; "
        f"the questions are {', '.join(engine_tree.KEYS)}"
    ]


def validate_product(
    directory: Path,
    dbt_dir: Path,
    lint: bool = True,
    domains: set[str] | None = None,
    products: list[Product] | None = None,
    metrics: dict[Path, list[str]] | None = None,
) -> list[str]:
    """Return every problem found; an empty list means the product is valid.

    With `domains`, the set the identity provider knows, a product in any other
    domain is a problem. `products` is every valid product and `metrics` what
    `semantic.defined_metrics` gives for them, for a caller that checks many products
    and reads them once.
    """
    try:
        product = _loaded(directory, products)
    except FileNotFoundError as error:
        return [f"missing file: {error.filename}"]
    except ValidationError as error:
        return _format(error)
    if products is None:
        products = load_valid_products(directory.parent.parent)

    issues = (
        _engine_choice_issues(product)
        + _contract_issues(product)
        + _model_issues(product, dbt_dir)
        + _landing_issues(product, dbt_dir)
        + _dependency_issues(product, products, dbt_dir)
        + semantic.semantic_issues(product, products, metrics)
    )
    if domains is not None and product.domain not in domains:
        issues.append(
            f"domain '{product.domain}' does not exist in the identity provider; "
            f"it needs a group domain-{product.domain}-owner"
        )
    if lint:
        issues += _lint_issues(product)
    return issues
