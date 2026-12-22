"""Load a script of the platform for a test, and stand in for the catalog it talks to.

The scripts under platform/ run inside images that have packages this test environment
does not, and they read settings when they are loaded. A test loads one by path with those
settings given, and with an empty stand-in for a package that is missing: no test reaches
a database, an object store or a server.
"""

import importlib
import importlib.util
import sys
import types
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from vend import scaffold
from vend.product import Engine, Product, load_product

PLATFORM = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class _Sql:
    text: str


def _stand_ins() -> dict[str, ModuleType]:
    psycopg = types.ModuleType("psycopg")
    psycopg.Error = type("Error", (Exception,), {})
    psycopg.Connection = type("Connection", (), {})
    psycopg.sql = types.ModuleType("psycopg.sql")
    psycopg.sql.Composable = _Sql
    psycopg.sql.SQL = type("SQL", (_Sql,), {})
    psycopg.sql.Identifier = type("Identifier", (_Sql,), {})
    botocore = types.ModuleType("botocore")
    botocore.exceptions = types.ModuleType("botocore.exceptions")
    botocore.exceptions.BotoCoreError = type("BotoCoreError", (Exception,), {})
    botocore.exceptions.ClientError = type("ClientError", (Exception,), {})
    metadata = types.ModuleType("metadata")
    metadata.workflow = types.ModuleType("metadata.workflow")
    metadata.workflow.metadata = types.ModuleType("metadata.workflow.metadata")
    metadata.workflow.metadata.MetadataWorkflow = type("MetadataWorkflow", (), {})
    return {
        "metadata": metadata,
        "metadata.workflow": metadata.workflow,
        "metadata.workflow.metadata": metadata.workflow.metadata,
        "psycopg": psycopg,
        "psycopg.sql": psycopg.sql,
        "boto3": types.ModuleType("boto3"),
        "botocore": botocore,
        "botocore.exceptions": botocore.exceptions,
    }


def load(script: str, monkeypatch: pytest.MonkeyPatch, **settings: str) -> ModuleType:
    """The script at platform/<script> as a module, loaded with these settings."""
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    for name, module in _stand_ins().items():
        try:
            importlib.import_module(name)
        except ImportError:
            monkeypatch.setitem(sys.modules, name, module)
    path = PLATFORM / script
    spec = importlib.util.spec_from_file_location(f"platform_{path.stem}_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def access_sync(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    (tmp_path / "products").mkdir()
    yield load(
        "access/sync.py",
        monkeypatch,
        LAKE_WAREHOUSE="lake",
        LANDING_BUCKET="landing",
        PRODUCTS_DIR=str(tmp_path / "products"),
        KUBERNETES_NAMESPACE="",
    )


def a_product(root: Path, domain: str, name: str, engine: Engine = Engine.DUCKDB) -> Product:
    """A freshly scaffolded product under this root, loaded."""
    scaffold.create(
        scaffold.ScaffoldRequest(
            domain=domain,
            product=name,
            base_url="https://example.test/api",
            resources=[name],
            key="id",
            engine=engine,
        ),
        root,
    )
    return load_product(root / "products" / domain / name)


@pytest.fixture
def catalog_sync(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    """The catalog sync, with a repository of its own as the platform directory."""
    (tmp_path / "products").mkdir()
    module = load(
        "catalog/sync.py",
        monkeypatch,
        PLATFORM_DIR=str(tmp_path),
        DBT_TARGET_DIR=str(tmp_path / "target"),
        OPENMETADATA_URL="http://openmetadata.test",
        OPENMETADATA_TOKEN="t",
    )
    yield module
    module.BUILDERS.clear()


@pytest.fixture
def bootstrap(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    yield load("catalog/bootstrap.py", monkeypatch, OPENMETADATA_URL="http://openmetadata.test")
