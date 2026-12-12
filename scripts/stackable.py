"""Bring the platform up on the local kind cluster, next to the Stackable operators.

    uv run python scripts/stackable.py

Needs kind, kubectl and stackablectl, and a cluster made with deploy/stackable/kind.yaml.
Secrets go from .env into Kubernetes Secrets; they are never written into a manifest.
"""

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


def main() -> None:
    env = env_file()
    subprocess.run(["kubectl", "create", "namespace", NAMESPACE], capture_output=True, check=False)
    apply_generated("secret", "generic", "platform-env", f"--from-env-file={ROOT / '.env'}")
    apply_generated(
        "secret",
        "generic",
        "trino-catalog-client",
        "--from-literal=clientId=trino",
        f"--from-literal=clientSecret={env['OIDC_TRINO_SECRET']}",
    )
    apply_generated("configmap", "trino-policy", f"--from-file={ROOT / 'platform/opa/trino.rego'}")
    kubectl("label", "--overwrite", "configmap", "trino-policy", "opa.stackable.tech/bundle=true")
    settings = {name: env[name] for name in SETTINGS}
    for manifest in ("platform.yaml", "access-sync.yaml", "trino.yaml"):
        text = Template((MANIFESTS / manifest).read_text()).safe_substitute(settings)
        print(kubectl("apply", "-f", "-", stdin=text).strip())


if __name__ == "__main__":
    main()
