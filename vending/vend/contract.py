"""The part of an ODCS data contract the platform reads.

The contract stays a full ODCS document; unknown fields are kept and ignored here.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

SUPPORTED_API_VERSION = "v3.1.0"


class _OdcsModel(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


# From least to most sensitive. Columns of the last two are masked for consumers
# unless the identity provider puts them in the group for that classification.
CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")
MASKED_CLASSIFICATIONS = ("confidential", "restricted")


class ContractProperty(_OdcsModel):
    name: str
    description: str | None = None
    logical_type: str | None = Field(default=None, alias="logicalType")
    physical_type: str | None = Field(default=None, alias="physicalType")
    classification: str | None = None
    required: bool = False
    unique: bool = False


class CustomProperty(_OdcsModel):
    property: str
    value: object = None


# The custom property on a schema object that names the column rows are filtered on.
ROW_FILTER = "rowFilter"
# Every custom property the platform reads on a schema object. One it does not know is
# refused: a misspelt rowFilter would otherwise leave the table without its filter.
OBJECT_PROPERTIES = frozenset({ROW_FILTER})


class ContractObject(_OdcsModel):
    name: str
    description: str | None = None
    physical_name: str | None = Field(default=None, alias="physicalName")
    properties: list[ContractProperty] = []
    custom_properties: list[CustomProperty] = Field(default=[], alias="customProperties")

    @property
    def row_filter(self) -> str | None:
        """The column whose value decides which rows a consumer sees, if any."""
        return next(
            (str(c.value) for c in self.custom_properties if c.property == ROW_FILTER), None
        )

    @property
    def table(self) -> str:
        return self.physical_name or self.name


class ContractServer(_OdcsModel):
    server: str
    type: str
    catalog: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")


class ContractDescription(_OdcsModel):
    purpose: str | None = None
    limitations: str | None = None


# The contract's custom property that holds one query a consumer can start from.
EXAMPLE_QUERY = "exampleQuery"


class Contract(_OdcsModel):
    api_version: str = Field(alias="apiVersion")
    kind: str
    id: str
    name: str
    status: str | None = None
    domain: str | None = None
    description: ContractDescription | None = None
    support: list[dict] = []
    custom_properties: list[CustomProperty] = Field(default=[], alias="customProperties")
    objects: list[ContractObject] = Field(default=[], alias="schema")
    servers: list[ContractServer] = []

    @property
    def is_draft(self) -> bool:
        return self.status == "draft"

    @property
    def missing_for_consumers(self) -> list[str]:
        """What a consumer needs to use the product and the contract does not say."""
        described = self.description or ContractDescription()
        wanted = {
            "description.purpose": described.purpose,
            "description.limitations": described.limitations,
            "support": self.support,
            f"customProperties.{EXAMPLE_QUERY}": any(
                c.property == EXAMPLE_QUERY and c.value for c in self.custom_properties
            ),
        }
        wanted |= {
            f"a description of {o.table} with its grain": o.description for o in self.objects
        }
        return [name for name, present in wanted.items() if not present]

    def server(self, name: str) -> ContractServer | None:
        return next((s for s in self.servers if s.server == name), None)


def load_contract(path: Path) -> Contract:
    return Contract.model_validate(yaml.safe_load(path.read_text()))
