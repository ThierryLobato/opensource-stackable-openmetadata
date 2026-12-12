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
    classification: str | None = None


class ContractObject(_OdcsModel):
    name: str
    physical_name: str | None = Field(default=None, alias="physicalName")
    properties: list[ContractProperty] = []

    @property
    def table(self) -> str:
        return self.physical_name or self.name


class ContractServer(_OdcsModel):
    server: str
    type: str
    catalog: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")


class Contract(_OdcsModel):
    api_version: str = Field(alias="apiVersion")
    kind: str
    id: str
    name: str
    domain: str | None = None
    objects: list[ContractObject] = Field(default=[], alias="schema")
    servers: list[ContractServer] = []

    def server(self, name: str) -> ContractServer | None:
        return next((s for s in self.servers if s.server == name), None)


def load_contract(path: Path) -> Contract:
    return Contract.model_validate(yaml.safe_load(path.read_text()))
