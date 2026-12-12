"""vend: order, check and list data products."""

import json
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from vend import dependencies, scaffold
from vend.product import (
    Engine,
    Product,
    ProductSpec,
    load_product,
    load_valid_products,
    product_directories,
)
from vend.validate import validate_product

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)

Root = Annotated[Path, typer.Option(help="Repository root.")]


@app.command()
def new(
    domain: Annotated[str, typer.Argument(help="Domain that owns the product.")],
    product: Annotated[str, typer.Argument(help="Name of the product.")],
    base_url: Annotated[str, typer.Option(help="Base URL of the source REST API.")],
    resource: Annotated[list[str], typer.Option(help="API resource to load; repeatable.")],
    key: Annotated[str, typer.Option(help="Column that identifies a record.")] = "id",
    engine: Annotated[
        Engine, typer.Option(help="Engine dbt builds silver and gold on.")
    ] = Engine.DUCKDB,
    param: Annotated[
        list[str] | None, typer.Option(help="Query parameter as key=value; repeatable.")
    ] = None,
    polars: Annotated[
        bool, typer.Option("--polars", help="Make gold a Polars Python model (duckdb only).")
    ] = False,
    root: Root = Path("."),
) -> None:
    """Create the contract, product definition and dbt models of a new product."""
    try:
        params = dict(item.split("=", 1) for item in param or [])
    except ValueError as error:
        typer.echo("error: --param must be key=value", err=True)
        raise typer.Exit(1) from error
    request = scaffold.ScaffoldRequest(
        domain, product, base_url, resource, key, engine, params, polars
    )
    try:
        created = scaffold.create(request, root)
    except (ValueError, FileExistsError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    for path in created:
        typer.echo(f"created {path.relative_to(root)}")


@app.command()
def validate(
    root: Root = Path("."),
    lint: Annotated[bool, typer.Option(help="Also run datacontract lint.")] = True,
) -> None:
    """Check every product; exits non-zero when any product has a problem."""
    directories = product_directories(root / "products")
    failed = 0
    for directory in directories:
        issues = validate_product(directory, root / "dbt", lint=lint)
        label = f"{directory.parent.name}/{directory.name}"
        typer.echo(f"{'FAIL' if issues else 'ok  '}  {label}")
        for issue in issues:
            typer.echo(f"      {issue}")
        failed += bool(issues)
    typer.echo(f"{len(directories) - failed} of {len(directories)} products valid")
    raise typer.Exit(1 if failed else 0)


def _runs(product: Product, products: list[Product], dbt_dir: Path) -> str:
    upstream = dependencies.upstream_products(product, products, dbt_dir)
    if upstream:
        return "after " + ", ".join(f"{p.domain}/{p.name}" for p in upstream)
    return product.spec.schedule or "manual"


@app.command(name="list")
def list_products(root: Root = Path(".")) -> None:
    """List products with their engine, what starts them and their contract tables."""
    valid = load_valid_products(root / "products")
    rows = [("PRODUCT", "ENGINE", "RUNS", "TABLES")]
    for directory in product_directories(root / "products"):
        label = f"{directory.parent.name}/{directory.name}"
        try:
            product = load_product(directory)
        except (ValidationError, FileNotFoundError):
            rows.append((label, "invalid", "-", "-"))
            continue
        rows.append(
            (
                label,
                product.spec.engine.value,
                _runs(product, valid, root / "dbt"),
                ", ".join(obj.table for obj in product.contract.objects),
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    for row in rows:
        typer.echo("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)))


@app.command()
def schema() -> None:
    """Print the JSON Schema of product.yml, for editor validation."""
    typer.echo(json.dumps(ProductSpec.model_json_schema(), indent=2))
