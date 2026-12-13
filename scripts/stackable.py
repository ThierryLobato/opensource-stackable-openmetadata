"""Bring the platform up on the local kind cluster, next to the Stackable operators.

    uv run python scripts/stackable.py

Needs kind, kubectl and stackablectl, and a cluster made with deploy/stackable/kind.yaml.
Secrets go from .env into Kubernetes Secrets; they are never written into a manifest.
"""

import json
import subprocess
import sys
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "deploy" / "stackable"
NAMESPACE = "platform"
# Not secret, and needed as plain values inside the manifests.
SETTINGS = ("LAKE_WAREHOUSE", "LAKE_BUCKET", "LANDING_BUCKET", "S3_REGION")


def kubectl(*args: str, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["kubectl", "-n", NAMESPACE, *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        sys.exit(f"kubectl {' '.join(args[:3])}: {result.stderr.strip()}")
    return result.stdout


def env_file() -> dict[str, str]:
    pairs = (
        line.split("=", 1)
        for line in (ROOT / ".env").read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {key.strip(): value.strip() for key, value in pairs}


def apply_generated(*create: str) -> None:
    """Create or update an object from a `kubectl create` command, without printing it."""
    kubectl("apply", "-f", "-", stdin=kubectl("create", *create, "--dry-run=client", "-o", "yaml"))


def apply_secret(name: str, values: dict[str, str]) -> None:
    """Create or update a Secret through standard input, so no value is on a command line."""
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "stringData": values,
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(secret))


def main() -> None:
    env = env_file()
    subprocess.run(["kubectl", "create", "namespace", NAMESPACE], capture_output=True, check=False)
    apply_secret("platform-env", env)
    apply_secret(
        "trino-catalog-client", {"clientId": "trino", "clientSecret": env["OIDC_TRINO_SECRET"]}
    )
    apply_secret("airflow-db", {"username": "airflow", "password": env["AIRFLOW_DB_PASSWORD"]})
    apply_secret(
        "airflow-admin",
        {
            "adminUser.username": env["AIRFLOW_ADMIN_USER"],
            "adminUser.firstname": "Platform",
            "adminUser.lastname": "Admin",
            "adminUser.email": "admin@example.com",
            "adminUser.password": env["AIRFLOW_ADMIN_PASSWORD"],
        },
    )
    apply_generated("configmap", "trino-policy", f"--from-file={ROOT / 'platform/opa/trino.rego'}")
    kubectl("label", "--overwrite", "configmap", "trino-policy", "opa.stackable.tech/bundle=true")
    settings = {name: env[name] for name in SETTINGS}
    # A finished Job cannot be changed in place, and the init scripts are safe to repeat.
    kubectl(
        "delete",
        "job",
        "postgres-init",
        "s3-init",
        "catalog-init",
        "--ignore-not-found",
    )
    for manifest in (
        "platform.yaml",
        "access-sync.yaml",
        "trino.yaml",
        "airflow.yaml",
        "openmetadata.yaml",
        "dashboard.yaml",
    ):
        text = Template((MANIFESTS / manifest).read_text()).safe_substitute(settings)
        print(kubectl("apply", "-f", "-", stdin=text).strip())


if __name__ == "__main__":
    main()
