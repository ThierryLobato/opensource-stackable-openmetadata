"""Bring the platform up on a local kind cluster, next to the Stackable operators.

    uv run poe stackable

Needs Docker, kind, kubectl and stackablectl. Makes the cluster, installs the operators,
builds the two images and applies the manifests, each only where it is missing or changed,
then waits until everything runs. Safe to repeat.
Secrets go from .env into Kubernetes Secrets; they are never written into a manifest.
"""

import json
import secrets
import subprocess
import sys
import time
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "deploy" / "stackable"
NAMESPACE = "platform"
CLUSTER = "platform"
STACKABLE = "26.11.0"
OPERATORS = ("commons", "secret", "listener", "opa", "trino", "airflow", "superset")
IMAGES = {
    "opensource-stackable-openmetadata/airflow-stackable:local": (
        "platform/airflow",
        "platform/airflow/Dockerfile.stackable",
    ),
    "opensource-stackable-openmetadata/streamlit:local": (
        "platform/streamlit",
        "platform/streamlit/Dockerfile",
    ),
    "opensource-stackable-openmetadata/superset:local": (
        "platform/superset",
        "platform/superset/Dockerfile",
    ),
}
# What the operators make after the manifests are applied; the rest is in the manifests.
OPERATED = (
    "trino-coordinator-default",
    "airflow-scheduler-default",
    "airflow-webserver-default",
    "superset-node-default",
)
WAIT_SECONDS = 1500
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


def run(*command: str) -> str:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        sys.exit(f"{' '.join(command[:3])}: {result.stderr.strip()[-2000:]}")
    return result.stdout


def cluster_with_operators() -> None:
    if CLUSTER not in run("kind", "get", "clusters").split():
        print("creating the kind cluster")
        run("kind", "create", "cluster", "--config", str(MANIFESTS / "kind.yaml"))
    # A cluster that was paused needs a moment before it answers again.
    deadline = time.monotonic() + 180
    while subprocess.run(
        ["kubectl", "get", "--raw", "/readyz"],
        capture_output=True,
        check=False,
    ).returncode:
        if time.monotonic() > deadline:
            sys.exit("the cluster does not answer; is its container running?")
        time.sleep(5)
    installed = json.loads(run("stackablectl", "operator", "installed", "-o", "json"))
    missing = [f"{name}={STACKABLE}" for name in OPERATORS if f"{name}-operator" not in installed]
    if missing:
        print(f"installing operators: {' '.join(missing)}")
        run("stackablectl", "operator", "install", *missing)


def images() -> None:
    for tag, (context, dockerfile) in IMAGES.items():
        print(f"building and loading {tag}")
        run("docker", "build", "-q", "-f", dockerfile, "-t", tag, context)
        run("kind", "load", "docker-image", tag, "--name", CLUSTER)


def lagging() -> list[str]:
    """Deployments and StatefulSets that do not have all their pods ready yet."""
    found = json.loads(kubectl("get", "deployments,statefulsets", "-o", "json"))["items"]
    names = {item["metadata"]["name"] for item in found}
    return sorted(
        [name for name in OPERATED if name not in names]
        + [
            item["metadata"]["name"]
            for item in found
            if item["status"].get("readyReplicas", 0) < item["spec"]["replicas"]
        ]
    )


def wait_until_running() -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while waiting := lagging():
        if time.monotonic() > deadline:
            sys.exit(f"not running after {WAIT_SECONDS // 60} minutes: {', '.join(waiting)}")
        print(f"waiting for {', '.join(waiting)}")
        time.sleep(20)
    print("everything runs")


def main() -> None:
    if not (ROOT / ".env").exists():
        run(sys.executable, str(ROOT / "scripts" / "init_env.py"))
    env = env_file()
    cluster_with_operators()
    images()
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
    apply_secret("superset-db", {"username": "superset", "password": env["SUPERSET_DB_PASSWORD"]})
    apply_secret(
        "superset-admin",
        {
            "adminUser.username": "operator-admin",
            "adminUser.firstname": "Operator",
            "adminUser.lastname": "Admin",
            "adminUser.email": "operator-admin@example.com",
            # Kept nowhere: Superset logs people in through the identity provider only.
            "adminUser.password": secrets.token_urlsafe(32),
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
        "superset-sync",
        "--ignore-not-found",
    )
    for manifest in (
        "platform.yaml",
        "access-sync.yaml",
        "trino.yaml",
        "airflow.yaml",
        "openmetadata.yaml",
        "dashboard.yaml",
        "superset.yaml",
    ):
        text = Template((MANIFESTS / manifest).read_text()).safe_substitute(settings)
        print(kubectl("apply", "-f", "-", stdin=text).strip())
    wait_until_running()


if __name__ == "__main__":
    main()
