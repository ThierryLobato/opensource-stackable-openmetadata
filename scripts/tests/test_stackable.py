"""A part of the platform gets the settings its manifests read, and no others."""

import subprocess
from pathlib import Path

import pytest
import stackable

ROOT = Path(__file__).resolve().parents[2]
OVERLAYS = ("overlays/kind", "overlays/k3d", "overlays/openshift", "overlays/haven")


def render(directory: str) -> str:
    return subprocess.run(
        ["kubectl", "kustomize", "--load-restrictor", "LoadRestrictionsNone", directory],
        cwd=ROOT / "deploy",
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def example_env() -> dict[str, str]:
    lines = (ROOT / ".env.example").read_text().splitlines()
    return {line.split("=")[0]: f"value-of-{line.split('=')[0]}" for line in lines if "=" in line}


def test_a_secret_holds_only_what_its_part_reads() -> None:
    rendered = """
kind: Deployment
metadata: {name: keycloak}
spec:
  env:
    - {name: A, valueFrom: {secretKeyRef: {name: env-keycloak, key: ONE}}}
    - {name: B, valueFrom: {secretKeyRef: {name: other, key: THREE}}}
---
kind: TrinoCatalog
spec: {password: {valueFromSecret: {name: env-trino-warehouse, key: TWO}}}
"""
    env = {"ONE": "1", "TWO": "2", "THREE": "3"}
    assert stackable.component_secrets(rendered, env) == {
        "env-keycloak": {"ONE": "1"},
        "env-trino-warehouse": {"TWO": "2"},
    }


def test_a_setting_that_env_lacks_stops_the_deployment() -> None:
    rendered = "spec: {secretKeyRef: {name: env-keycloak, key: MISSING}}"
    with pytest.raises(SystemExit, match="MISSING"):
        stackable.component_secrets(rendered, {})


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_no_manifest_reads_the_secret_that_held_everything(overlay: str) -> None:
    rendered = render(overlay)
    assert "platform-env" not in rendered
    found = stackable.component_secrets(rendered, example_env())
    assert len(found) >= 15
    # No part holds more than a quarter of what .env has.
    assert max(map(len, found.values())) <= len(example_env()) // 4
