"""vend: order, check and list data products."""

import json
import os
import sys
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from vend import codeowners, dependencies, engine_tree, idp, idp_admin, scaffold, semantic
from vend.product import (
    Engine,
    Product,
    ProductSpec,
    load_product,
    load_valid_products,
    product_directories,
)
from vend.validate import engine_warnings, validate_apps, validate_product

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)

Root = Annotated[Path, typer.Option(help="Repository root.")]
Answers = Annotated[
    list[str] | None,
    typer.Option(
        "--answer",
        help="Answer to a question of the engine tree, as question=yes or question=no; "
        f"repeatable. Questions: {', '.join(engine_tree.KEYS)}.",
    ),
]
_YES_NO = {"yes": True, "no": False}


def _advice(answer: list[str] | None) -> engine_tree.Advice:
    """Weigh the engines with the answers given, asking for the ones that are missing.

    Without a terminal a question that got no answer counts as a no, as long as at least
    one answer was given.
    """
    answers: dict[str, bool] = {}
    for item in answer or []:
        key, _, value = item.partition("=")
        if key not in engine_tree.KEYS or value not in _YES_NO:
            typer.echo(
                f"error: --answer must be question=yes or question=no, with question one of "
                f"{', '.join(engine_tree.KEYS)}",
                err=True,
            )
            raise typer.Exit(1)
        answers[key] = _YES_NO[value]
    if sys.stdin.isatty():
        while question := engine_tree.next_question(answers):
            answers[question.key] = typer.confirm(question.question, default=False)
    elif not answers:
        typer.echo(
            "error: nothing to go on; give --engine, or answers such as "
            f"--answer {engine_tree.KEYS[1]}=yes. Questions: {', '.join(engine_tree.KEYS)}",
            err=True,
        )
        raise typer.Exit(1)
    return engine_tree.advise(answers)


def _chosen(advice: engine_tree.Advice) -> Engine:
    """The engine the advice names, or the team's pick where it names none."""
    if advice.engine:
        return advice.engine
    names = [e.value for e in Engine]
    if not sys.stdin.isatty():
        typer.echo(f"error: choose one with --engine: {', '.join(names)}", err=True)
        raise typer.Exit(1)
    picked = typer.prompt(f"Which engine ({', '.join(names)})")
    if picked not in names:
        typer.echo(f"error: '{picked}' is not one of {', '.join(names)}", err=True)
        raise typer.Exit(1)
    return Engine(picked)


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
        Engine | None,
        typer.Option(
            help="Engine dbt builds bronze, silver and gold on. Left out, the questions of "
            "`vend engine` advise one."
        ),
    ] = None,
    answer: Answers = None,
    param: Annotated[
        list[str] | None, typer.Option(help="Query parameter as key=value; repeatable.")
    ] = None,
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
    choice: dict[str, bool] = {}
    if engine is None or answer:
        advice = _advice(answer)
        choice = advice.answers
        typer.echo(engine_tree.explain(advice))
        typer.echo("")
        engine = engine or _chosen(advice)
    request = scaffold.ScaffoldRequest(
        domain,
        product,
        base_url,
        resource,
        shared[0] if shared else "id",
        engine,
        params,
        keys,
        kind,
        choice,
    )
    try:
        created = scaffold.create(request, root)
    except (ValueError, FileExistsError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    for path in created:
        typer.echo(f"created {path.relative_to(root)}")


@app.command()
def engine(
    answer: Answers = None,
    compare: Annotated[
        bool, typer.Option("--compare", help="Show what every engine is good at, ask nothing.")
    ] = False,
    markdown: Annotated[
        bool, typer.Option("--markdown", help="Print the tree as the README has it.")
    ] = False,
) -> None:
    """Advise an engine for a product: what it needs, set against what each engine is good at."""
    if markdown:
        typer.echo(f"{engine_tree.diagram()}\n\n{engine_tree.markdown()}")
    elif compare:
        typer.echo(engine_tree.compare())
    else:
        typer.echo(engine_tree.explain(_advice(answer)))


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


idp_app = typer.Typer(help="The local identity provider.", no_args_is_help=True)
app.add_typer(idp_app, name="idp")


@idp_app.command()
def update(root: Root = Path(".")) -> None:
    """Bring a realm that already runs in line with platform/keycloak/realm.json.

    A realm is imported once, so run this after pulling a release that changed it. Sets
    where a browser may come back to, the groups of the platform's service accounts and
    the realm's switches; it takes no membership away. Signs in as the realm's
    administrator, as `vend domain` does, and reads the browser addresses from the same
    settings the identity provider was started with.
    """
    url = os.environ.get("VEND_IDP_URL", "http://localhost:8082")
    token = idp_admin.admin_token(
        url, os.environ.get("VEND_IDP_ADMIN", "admin"), os.environ["KEYCLOAK_ADMIN_PASSWORD"]
    )
    realm = idp_admin.Realm(url, os.environ.get("VEND_IDP_REALM", "platform"), token)
    wanted = json.loads((root / "platform" / "keycloak" / "realm.json").read_text())
    try:
        changed = idp_admin.update_realm(realm, wanted, os.environ)
    except RuntimeError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for line in changed:
        typer.echo(f"set  {line}")
    typer.echo(f"the realm {'is now' if changed else 'was already'} as realm.json has it")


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
    products = load_valid_products(root / "products")
    metrics = semantic.defined_metrics(products)
    failed = 0
    for directory in directories:
        issues = validate_product(
            directory, root / "dbt", lint=lint, domains=domains, products=products, metrics=metrics
        )
        label = f"{directory.parent.name}/{directory.name}"
        typer.echo(f"{'FAIL' if issues else 'ok  '}  {label}")
        for issue in issues:
            typer.echo(f"      {issue}")
        for warning in engine_warnings(directory, products):
            typer.echo(f"      note: {warning}")
        failed += bool(issues)
    typer.echo(f"{len(directories) - failed} of {len(directories)} products valid")
    for name, issues in validate_apps(root, products).items():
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
