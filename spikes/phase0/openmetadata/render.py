"""Render OpenMetadata ingestion workflows for the spike into ./generated (never committed)."""

import base64
import pathlib
import re

import yaml
from cryptography.fernet import Fernet

HERE = pathlib.Path(__file__).parent
OUT = HERE / "generated"
SERVICE = "lake_trino"


def bot_token() -> str:
    compose = (HERE / "docker-compose.om.yml").read_text()
    key = re.search(r"FERNET_KEY:\s*\$\{FERNET_KEY:-([^}]+)\}", compose).group(1)
    encrypted = (OUT / "bot_token.enc").read_text().strip().removeprefix("fernet:")
    urlsafe_key = base64.urlsafe_b64encode(base64.b64decode(key))
    return Fernet(urlsafe_key).decrypt(encrypted.encode()).decode()


def workflow_config(token: str) -> dict:
    return {
        "loggerLevel": "INFO",
        "openMetadataServerConfig": {
            "hostPort": "http://openmetadata-server:8585/api",
            "authProvider": "openmetadata",
            "securityConfig": {"jwtToken": token},
        },
    }


def main() -> None:
    token = bot_token()
    (OUT / "token").write_text(token)
    metadata = {
        "source": {
            "type": "trino",
            "serviceName": SERVICE,
            "serviceConnection": {
                "config": {
                    "type": "Trino",
                    "hostPort": "trino:8080",
                    "username": "openmetadata",
                    "catalog": "lake",
                }
            },
            "sourceConfig": {
                "config": {
                    "type": "DatabaseMetadata",
                    "schemaFilterPattern": {"includes": ["^spike_.*"]},
                }
            },
        },
        "sink": {"type": "metadata-rest", "config": {}},
        "workflowConfig": workflow_config(token),
    }
    (OUT / "trino_metadata.yaml").write_text(yaml.safe_dump(metadata))
    for engine in ("duckdb", "trino", "spark"):
        target = f"/work/dbt/target_{engine}"
        dbt = {
            "source": {
                "type": "dbt",
                "serviceName": SERVICE,
                "sourceConfig": {
                    "config": {
                        "type": "DBT",
                        "dbtConfigSource": {
                            "dbtConfigType": "local",
                            "dbtCatalogFilePath": f"{target}/catalog.json",
                            "dbtManifestFilePath": f"{target}/manifest.json",
                            "dbtRunResultsFilePath": f"{target}/run_results.json",
                        },
                    }
                },
            },
            "sink": {"type": "metadata-rest", "config": {}},
            "workflowConfig": workflow_config(token),
        }
        (OUT / f"dbt_{engine}.yaml").write_text(yaml.safe_dump(dbt))


if __name__ == "__main__":
    main()
