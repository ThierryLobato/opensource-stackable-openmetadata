"""Names derived from a product's place in the repository.

Everything downstream (DAG ids, schemas, model paths) follows from the directory
products/<domain>/<product>/, so a name never has to be configured twice.
"""

import re

LAYERS = ("bronze", "silver", "gold")
SEPARATOR = "__"
NAME = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
_NAME = re.compile(rf"^{NAME}$")
# What a lake table is called while DuckDB builds it aside, before it takes the place of
# the one that is there. Not a table of any product: nothing lists it, shares it or reads it.
BUILDING = "__dbt_tmp"
# ClickHouse builds aside as well, under names of dbt's own: `__dbt_backup`, `__dbt_new_data`
# and more. This is what they all have in them.
BUILDING_MARK = "__dbt_"


def is_being_built(table: str) -> bool:
    return BUILDING_MARK in table


def is_valid_name(name: str) -> bool:
    """Lowercase snake_case without a double underscore, which is the separator."""
    return bool(_NAME.match(name))


def store_connection(store: str, domain: str, role: str = "domain") -> str:
    """The connection of a domain to an engine that keeps its tables itself.

    No domain has the separator in its name, so the one of the contract test is never that
    of another domain.
    """
    return f"{store}_{domain}" if role == "domain" else f"{role}_{domain}{SEPARATOR}{store}"


def dag_id(domain: str, product: str) -> str:
    return f"{domain}{SEPARATOR}{product}"


def schema(domain: str, layer: str) -> str:
    return f"{domain}{SEPARATOR}{layer}"


def model_name(product: str, name: str) -> str:
    return f"{product}{SEPARATOR}{name}"


def model_path(domain: str, product: str) -> str:
    return f"models/{domain}/{product}"


def landing_prefix(domain: str) -> str:
    """The part of the landing zone a domain's keys reach."""
    return domain


def landing_path(domain: str, product: str) -> str:
    """Where a product's source data lands, inside its domain's part."""
    return f"{landing_prefix(domain)}/{product}"


# Where a run leaves what the catalog sync reads of it: dbt's artifacts and the outcome of
# the contract test. A domain's key writes only under the domain's own name.
ARTIFACTS_BUCKET = "artifacts"


def artifacts_path(domain: str, product: str) -> str:
    """Where a product's runs leave their artifacts, inside its domain's part."""
    return f"{domain}/{product}"


def identity_secret(connection: str) -> str:
    """The Kubernetes Secret that holds what an Airflow connection of this name would."""
    return f"identity-{connection.replace('_', '-')}"


def asset_name(domain: str, product: str) -> str:
    """The Airflow asset a product updates when a run passed its contract test."""
    return f"product/{domain}/{product}"
