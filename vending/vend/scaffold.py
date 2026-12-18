"""Generate the files of a new data product."""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from jinja2 import ChoiceLoader, Environment, PackageLoader, StrictUndefined

from vend import naming
from vend.contract import SUPPORTED_API_VERSION
from vend.product import PRODUCT_FILE, Engine
from vend.semantic import SEMANTIC_FILE

# Every engine has its own bronze; Trino, Spark and Postgres share silver and gold, written in
# the SQL all three accept, with only the lint dialect differing.
SHARED_TEMPLATES = {Engine.TRINO: "ansi", Engine.SPARK: "ansi", Engine.POSTGRES: "ansi"}
SQLFLUFF_DIALECT = {
    Engine.DUCKDB: "duckdb",
    Engine.TRINO: "trino",
    Engine.SPARK: "sparksql",
    Engine.POSTGRES: "postgres",
}


class Kind(StrEnum):
    """What a gold table holds: things that happened, or the things they happened to."""

    FCT = "fct"
    DIM = "dim"


@dataclass(frozen=True)
class ScaffoldRequest:
    domain: str
    product: str
    base_url: str
    resources: list[str]
    key: str
    engine: Engine = Engine.DUCKDB
    params: dict[str, str] = field(default_factory=dict)
    polars: bool = False
    # Resources whose identifying column is not `key`.
    keys: dict[str, str] = field(default_factory=dict)
    kind: Kind = Kind.FCT
    # The answers to the engine questions, when the engine was chosen with them.
    engine_choice: dict[str, bool] = field(default_factory=dict)


def _environment(engine: Engine) -> Environment:
    # The generated files contain dbt's own {{ }} and {% %}, so the templates use [[ ]] and [% %].
    return Environment(
        loader=ChoiceLoader(
            [
                PackageLoader("vend", f"templates/{name}")
                for name in (engine.value, SHARED_TEMPLATES.get(engine), "common")
                if name
            ]
        ),
        variable_start_string="[[",
        variable_end_string="]]",
        block_start_string="[%",
        block_end_string="%]",
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )


def plan(request: ScaffoldRequest, root: Path) -> dict[Path, str]:
    """Return every file to create, keyed by path, without touching the disk."""
    for kind, name in (("domain", request.domain), ("product", request.product)):
        if not naming.is_valid_name(name):
            raise ValueError(f"{kind} '{name}' must be lowercase snake_case without '__'")
    if request.polars and request.engine is not Engine.DUCKDB:
        raise ValueError("a Polars model runs inside dbt-duckdb; use it with engine duckdb")
    unknown = sorted(set(request.keys) - set(request.resources))
    if unknown:
        raise ValueError(f"--key names a resource that is not loaded: {', '.join(unknown)}")
    keys = {resource: request.keys.get(resource, request.key) for resource in request.resources}

    env = _environment(request.engine)
    context = {
        "domain": request.domain,
        "product": request.product,
        "base_url": request.base_url,
        "resources": request.resources,
        "keys": keys,
        "kind": request.kind.value,
        "engine": request.engine.value,
        "engine_choice": request.engine_choice,
        "catalog": request.engine.catalog,
        "params": request.params,
        "dialect": SQLFLUFF_DIALECT[request.engine],
        "api_version": SUPPORTED_API_VERSION,
        "gold_schema": naming.schema(request.domain, "gold"),
        "landing_path": naming.landing_path(request.domain, request.product),
    }
    product_dir = root / "products" / request.domain / request.product
    models = root / "dbt" / naming.model_path(request.domain, request.product)

    def render(template: str, **extra: str) -> str:
        return env.get_template(template).render(**context, **extra)

    files = {
        product_dir / "contract.odcs.yaml": render("contract.odcs.yaml.j2"),
        product_dir / PRODUCT_FILE: render("product.yml.j2"),
        product_dir / SEMANTIC_FILE: render("semantic.ossie.yaml.j2"),
        models / "sources.yml": render("sources.yml.j2"),
        models / "schema.yml": render("schema.yml.j2"),
    }
    for resource in request.resources:
        names = {
            "bronze": naming.model_name(request.product, f"raw_{resource}"),
            "silver": naming.model_name(request.product, resource),
            "gold": naming.model_name(request.product, f"{request.kind.value}_{resource}"),
        }
        for layer, model in names.items():
            suffix = "py" if request.polars and layer == "gold" else "sql"
            files[models / layer / f"{model}.{suffix}"] = render(
                f"{layer}.{suffix}.j2", resource=resource, key=keys[resource]
            )
    return files


def create(request: ScaffoldRequest, root: Path) -> list[Path]:
    files = plan(request, root)
    existing = [path for path in files if path.exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite {existing[0].relative_to(root)}")
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return list(files)
