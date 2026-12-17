"""vend: order, check and list data products."""

import json
import os
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from vend import codeowners, dependencies, idp, idp_admin, scaffold
from vend.product import (
    Engine,
    Product,
    ProductSpec,
    load_product,
    load_valid_products,
    product_directories,
)
from vend.validate import validate_apps, validate_product

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)

Root = Annotated[Path, typer.Option(help="Repository root.")]


@app.command()
def new(
    domain: Annotated[str, typer.Argument(help="Domain that owns the product.")],
    product: Annotated[str, typer.Argument(help="Name of the product.")],
    base_url: Annotated[str, typer.Option(help="Base URL of the source REST API.")],
    resource: Annotated[list[str], typer.Option(help="API resource to load; repeatable.")],
    key: Annotated[
        list[str] | None,
        typer.Option(
            help="Column that identifies a record, or resource=column for one resource; "
            "repeatable. Default: id."
        ),
    ] = None,
    engine: Annotated[
        Engine, typer.Option(help="Engine dbt builds bronze, silver and gold on.")
    ] = Engine.DUCKDB,
    param: Annotated[
        list[str] | None, typer.Option(help="Query parameter as key=value; repeatable.")
    ] = None,
    polars: Annotated[
        bool, typer.Option("--polars", help="Make gold a Polars Python model (duckdb only).")
    ] = False,
    kind: Annotated[
        scaffold.Kind,
        typer.Option(help="What gold holds: fct for what happened, dim for what it happened to."),
    ] = scaffold.Kind.FCT,
    root: Root = Path("."),
) -> None:
    """Create the contract, product definition and dbt models of a new product."""
    try:
        params = dict(item.split("=", 1) for item in param or [])
    except ValueError as error:
        typer.echo("error: --param must be key=value", err=True)
        raise typer.Exit(1) from error
    keys = dict(item.split("=", 1) for item in key or [] if "=" in item)
    shared = [item for item in key or [] if "=" not in item]
    if len(shared) > 1:
        typer.echo(
            "error: give one --key for all resources, the others as resource=column", err=True
        )
        raise typer.Exit(1)
    request = scaffold.ScaffoldRequest(
        domain,
        product,
        base_url,
        resource,
        shared[0] if shared else "id",
        engine,
        params,
        polars,
        keys,
        kind,
    )
    try:
        created = scaffold.create(request, root)
    except (ValueError, FileExistsError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    for path in created:
        typer.echo(f"created {path.relative_to(root)}")


@app.command()
def domain(
    name: Annotated[str, typer.Argument(help="Domain to create, for example marketing.")],
) -> None:
    """Create a domain in the local identity provider, or complete one that is half there.

    Makes the owner, consumer and tester groups and the two clients, and lets the access
    sync read the secrets of those clients. Signs in as the realm's administrator: reads
    VEND_IDP_URL, VEND_IDP_REALM, VEND_IDP_ADMIN and KEYCLOAK_ADMIN_PASSWORD.
    """
    url = os.environ.get("VEND_IDP_URL", "http://localhost:8082")
    token = idp_admin.admin_token(
        url, os.environ.get("VEND_IDP_ADMIN", "admin"), os.environ["KEYCLOAK_ADMIN_PASSWORD"]
    )
    realm = idp_admin.Realm(url, os.environ.get("VEND_IDP_REALM", "platform"), token)
    try:
        created = idp_admin.add_domain(realm, name)
    except (ValueError, RuntimeError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for line in created:
        typer.echo(f"created  {line}")
    typer.echo(f"domain {name} is {'in place' if created else 'already complete'}")


@app.command()
def validate(
    root: Root = Path("."),
    lint: Annotated[bool, typer.Option(help="Also run datacontract lint.")] = True,
    check_idp: Annotated[
        bool,
        typer.Option(
            "--idp/--no-idp",
            help="Also check that each domain exists in the identity provider. Reads "
            "VEND_IDP_URL, VEND_IDP_REALM, VEND_IDP_CLIENT and OIDC_DOMAIN_READER_SECRET.",
        ),
    ] = False,
) -> None:
    """Check every product; exits non-zero when any product has a problem."""
    directories = product_directories(root / "products")
    domains = None
    if check_idp:
        domains = idp.known_domains(
            os.environ.get("VEND_IDP_URL", "http://localhost:8082"),
            os.environ.get("VEND_IDP_REALM", "platform"),
            os.environ.get("VEND_IDP_CLIENT", "domain-reader"),
            os.environ["OIDC_DOMAIN_READER_SECRET"],
        )
    failed = 0
    for directory in directories:
        issues = validate_product(directory, root / "dbt", lint=lint, domains=domains)
        label = f"{directory.parent.name}/{directory.name}"
        typer.echo(f"{'FAIL' if issues else 'ok  '}  {label}")
        for issue in issues:
            typer.echo(f"      {issue}")
        failed += bool(issues)
    typer.echo(f"{len(directories) - failed} of {len(directories)} products valid")
    for name, issues in validate_apps(root).items():
        typer.echo(f"{'FAIL' if issues else 'ok  '}  app {name}")
        for issue in issues:
            typer.echo(f"      {issue}")
        failed += bool(issues)
    raise typer.Exit(1 if failed else 0)


@app.command(name="codeowners")
def write_codeowners(
    organisation: Annotated[
        str, typer.Option("--org", help="GitHub organisation that has a team per owner group.")
    ],
    root: Root = Path("."),
    write: Annotated[
        bool, typer.Option(help="Write .github/CODEOWNERS; default is to print.")
    ] = False,
) -> None:
    """Make the owner group of each domain the reviewer of that domain's products."""
    content = codeowners.render(root / "products", organisation)
    if not write:
        typer.echo(content, nl=False)
        return
    target = root / ".github" / "CODEOWNERS"
    target.parent.mkdir(exist_ok=True)
    target.write_text(content)
    typer.echo(f"wrote {target}")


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
