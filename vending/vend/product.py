"""product.yml: how the platform builds a data product."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from vend import naming
from vend.contract import Contract, load_contract

PRODUCT_FILE = "product.yml"


class Engine(StrEnum):
    DUCKDB = "duckdb"
    TRINO = "trino"
    SPARK = "spark"


class RestApiSource(BaseModel):
    """Paginated JSON API; every resource becomes a folder of Parquet files."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["rest_api"]
    base_url: str = Field(pattern=r"^https?://")
    resources: list[str] = Field(min_length=1)
    params: dict[str, str] = {}

    @field_validator("resources")
    @classmethod
    def _resource_names(cls, resources: list[str]) -> list[str]:
        invalid = [r for r in resources if not naming.is_valid_name(r)]
        if invalid:
            raise ValueError(f"resource names must be lowercase snake_case: {invalid}")
        return resources


class ProductSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract: str = Field(
        default="contract.odcs.yaml",
        description="Path of the ODCS data contract, relative to this file.",
    )
    engine: Engine = Field(
        default=Engine.DUCKDB,
        description="Engine dbt builds silver and gold on. Bronze is always landed by DuckDB.",
    )
    schedule: str | None = Field(
        default=None,
        description=(
            "Cron expression or @preset; leave out for manual runs only. Not allowed on a "
            "product that reads other products: it runs when those have finished."
        ),
    )
    source: RestApiSource

    @field_validator("schedule")
    @classmethod
    def _cron(cls, schedule: str | None) -> str | None:
        if schedule is None or schedule.startswith("@") or len(schedule.split()) == 5:
            return schedule
        raise ValueError("schedule must be a five-field cron expression or an @preset")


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
        domain=directory.parent.name,
        name=directory.name,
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
