"""product.yml: how the platform builds a data product."""

import ipaddress
import re
import urllib.parse
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)

from vend import naming
from vend.contract import Contract, load_contract

PRODUCT_FILE = "product.yml"
# Names that only mean something inside the platform's own network.
_INTERNAL_SUFFIXES = (".localhost", ".local", ".internal", ".svc", ".cluster.local")


# Minute, hour, day of month, month, day of week: lowest and highest value, and names.
_CRON_FIELDS = (
    (0, 59, ()),
    (0, 23, ()),
    (1, 31, ()),
    (1, 12, ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")),
    (0, 7, ("sun", "mon", "tue", "wed", "thu", "fri", "sat")),
)
_CRON_PRESETS = ("@hourly", "@daily", "@weekly", "@monthly", "@quarterly", "@yearly")


def _cron_value(text: str, low: int, high: int, names: tuple[str, ...]) -> bool:
    if text.lower() in names:
        return True
    return text.isdigit() and low <= int(text) <= high


def _cron_field(field: str, low: int, high: int, names: tuple[str, ...]) -> bool:
    for item in field.split(","):
        span, _, step = item.partition("/")
        if "/" in item and not (step.isdigit() and int(step) > 0):
            return False
        if span == "*":
            continue
        ends = span.split("-")
        if len(ends) > 2 or not all(_cron_value(end, low, high, names) for end in ends):
            return False
    return True


def is_valid_schedule(schedule: str) -> bool:
    """A five-field cron expression whose fields are in range, or a preset."""
    if schedule.startswith("@"):
        return schedule in _CRON_PRESETS
    fields = schedule.split()
    return len(fields) == 5 and all(
        _cron_field(field, *limits) for field, limits in zip(fields, _CRON_FIELDS, strict=True)
    )


# A path that reaches a task command as text: nothing a shell or a template reads.
_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")


def _plain_name(name: str) -> str:
    # Domain and product come from directory names and reach task commands the same way.
    if not naming.is_valid_name(name):
        raise ValueError(f"directory '{name}' must be lowercase snake_case without '__'")
    return name


_NAME = TypeAdapter(Annotated[str, AfterValidator(_plain_name)])


def _no_template(value: str) -> str:
    """Airflow renders task commands as templates; a definition must not be one."""
    if any(mark in value for mark in ("{{", "{%", "{#")):
        raise ValueError("must not contain template markers such as '{{'")
    return value


def _is_internal(host: str) -> bool:
    try:
        return not ipaddress.ip_address(host.strip("[]")).is_global
    except ValueError:
        return "." not in host or host == "localhost" or host.endswith(_INTERNAL_SUFFIXES)


class Engine(StrEnum):
    DUCKDB = "duckdb"
    TRINO = "trino"
    SPARK = "spark"
    POSTGRES = "postgres"
    CLICKHOUSE = "clickhouse"

    @property
    def catalog(self) -> str:
        """The Trino catalog in which people read what this engine builds."""
        return {Engine.POSTGRES: "warehouse", Engine.CLICKHOUSE: "clickhouse"}.get(self, "lake")


class RestApiSource(BaseModel):
    """Paginated JSON API; every resource becomes a folder of Parquet files."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["rest_api"]
    base_url: str = Field(pattern=r"^https?://")
    resources: list[str] = Field(min_length=1)
    params: dict[str, str] = {}

    @field_validator("base_url")
    @classmethod
    def _public_address(cls, base_url: str) -> str:
        host = urllib.parse.urlsplit(_no_template(base_url)).hostname or ""
        if _is_internal(host.lower()):
            raise ValueError(
                f"'{host}' is an address inside the platform's own network; a source is "
                "an address on the internet"
            )
        return base_url

    @field_validator("params")
    @classmethod
    def _plain_params(cls, params: dict[str, str]) -> dict[str, str]:
        for text in (*params, *params.values()):
            _no_template(text)
        return params

    @field_validator("resources")
    @classmethod
    def _resource_names(cls, resources: list[str]) -> list[str]:
        invalid = [r for r in resources if not naming.is_valid_name(r)]
        if invalid:
            raise ValueError(f"resource names must be lowercase snake_case: {invalid}")
        return resources


class ProductSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_version: Literal["v1"] = Field(
        alias="apiVersion",
        description="Version of this file's format, so a later format can be told apart.",
    )
    contract: str = Field(
        default="contract.odcs.yaml",
        description="Path of the ODCS data contract, relative to this file.",
    )
    engine: Engine = Field(
        description="Engine dbt builds bronze, silver and gold on. None is the default.",
    )
    engine_choice: dict[str, bool] | None = Field(
        default=None,
        description=(
            "The answers given to the questions of `vend engine` when the engine was chosen. "
            "`vend validate` warns when they lead to another engine than `engine`."
        ),
    )
    schedule: str | None = Field(
        default=None,
        description=(
            "Cron expression or @preset; leave out for manual runs only. Not allowed on a "
            "product that reads other products: it runs when those have finished."
        ),
    )
    source: RestApiSource

    @field_validator("contract")
    @classmethod
    def _contract_beside_the_product(cls, contract: str) -> str:
        path = PurePosixPath(contract.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or not _PATH.match(_no_template(contract)):
            raise ValueError(
                "the contract is a file inside the product's own directory, named with "
                "letters, digits, '.', '_', '-' and '/'"
            )
        return contract

    @field_validator("schedule")
    @classmethod
    def _cron(cls, schedule: str | None) -> str | None:
        if schedule is None or is_valid_schedule(schedule):
            return schedule
        raise ValueError(
            "schedule must be a five-field cron expression with every field in range, or "
            f"one of {', '.join(_CRON_PRESETS)}"
        )


@dataclass(frozen=True)
class Product:
    domain: str
    name: str
    directory: Path
    spec: ProductSpec
    contract: Contract

    @property
    def dag_id(self) -> str:
        return naming.dag_id(self.domain, self.name)

    @property
    def model_path(self) -> str:
        return naming.model_path(self.domain, self.name)

    @property
    def contract_path(self) -> Path:
        return self.directory / self.spec.contract

    def schema(self, layer: str) -> str:
        return naming.schema(self.domain, layer)


def load_product(directory: Path) -> Product:
    """Load products/<domain>/<product>/; raises on a missing or invalid file."""
    spec = ProductSpec.model_validate(yaml.safe_load((directory / PRODUCT_FILE).read_text()))
    return Product(
        domain=_NAME.validate_python(directory.parent.name),
        name=_NAME.validate_python(directory.name),
        directory=directory,
        spec=spec,
        contract=load_contract(directory / spec.contract),
    )


def product_directories(products_root: Path) -> list[Path]:
    return sorted(path.parent for path in products_root.glob(f"*/*/{PRODUCT_FILE}"))


def load_valid_products(products_root: Path) -> list[Product]:
    """Every product that loads; broken definitions are left out."""
    products = []
    for directory in product_directories(products_root):
        try:
            products.append(load_product(directory))
        except (ValidationError, FileNotFoundError):
            continue
    return products
