"""Bring the platform up on a local cluster, next to the Stackable operators.

    uv run poe stackable    on kind
    uv run poe k3d          on k3d

Needs Docker, kubectl, stackablectl and kind or k3d. Makes the cluster, installs the
operators, builds the images and applies the manifests, each only where it is missing or
changed, then waits until everything runs. Safe to repeat.
Secrets go from .env into Kubernetes Secrets; they are never written into a manifest.
"""

import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OVERLAYS = ROOT / "deploy" / "overlays"
NAMESPACE = "platform"
# The name of a Secret that holds what one part of the platform reads from .env.
COMPONENT_SECRET = "env-"
CLUSTER = "platform"
STACKABLE = "26.11.0"
OPERATORS = ("commons", "secret", "listener", "opa", "trino", "airflow", "superset")
IMAGES = {
    "opensource-stackable-openmetadata/postgres:local": (
        "platform/postgres",
        "platform/postgres/Dockerfile",
    ),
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
INIT_JOBS = ("postgres-init", "s3-init", "catalog-init", "superset-sync")
JOB_WAIT_SECONDS = 300
# Where the cluster keeps which build of each local image its pods were last given.
LOCAL_IMAGES = "local-images"
# Not secret, and written as plain values in the manifests; .env has to agree with them.
SETTINGS = {
    "LAKE_WAREHOUSE": "lake",
    "LAKE_BUCKET": "lake",
    "LANDING_BUCKET": "landing",
    "S3_REGION": "local-01",
}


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


def apply_secret(name: str, values: dict[str, str]) -> None:
    """Create or update a Secret through standard input, so no value is on a command line."""
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "stringData": values,
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(secret))


def component_secrets(rendered: str, env: dict[str, str]) -> dict[str, dict[str, str]]:
    """A Secret per part of the platform, holding only the settings its manifests read."""
    found: dict[str, dict[str, str]] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            name, key = node.get("name"), node.get("key")
            if isinstance(name, str) and name.startswith(COMPONENT_SECRET) and key:
                if key not in env:
                    sys.exit(f"{name} reads {key}, which .env does not have")
                found.setdefault(name, {})[key] = env[key]
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for document in yaml.safe_load_all(rendered):
        walk(document)
    return found


def apply_platform_secrets(env: dict[str, str], rendered: str) -> None:
    # The access check is applied by hand, apart from the rest; its Secret is ready for it.
    check = (ROOT / "deploy" / "stackable" / "access-check.yaml").read_text()
    for name, values in component_secrets(f"{rendered}\n---\n{check}", env).items():
        apply_secret(name, values)
    # What held every setting at once, on a cluster from before each part had its own.
    kubectl("delete", "secret", "platform-env", "--ignore-not-found")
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


def at_work(jobs: list[dict]) -> list[str]:
    """The init jobs that have a pod running: taking one away breaks it off halfway."""
    return sorted(
        job["metadata"]["name"]
        for job in jobs
        if job["metadata"]["name"] in INIT_JOBS and job["status"].get("active")
    )


def delete_finished_jobs() -> None:
    """A finished Job cannot be changed in place, and the init scripts are safe to repeat.

    One that still runs, from a deployment started a moment ago, is waited for. Not for
    ever: a job that hangs on something this deployment repairs has to be removed by hand.
    """
    deadline = time.monotonic() + JOB_WAIT_SECONDS
    while running := at_work(json.loads(kubectl("get", "jobs", "-o", "json"))["items"]):
        if time.monotonic() > deadline:
            sys.exit(
                f"still running after {JOB_WAIT_SECONDS // 60} minutes: {', '.join(running)}; "
                f"to break it off: kubectl delete job {' '.join(running)} -n {NAMESPACE}"
            )
        print(f"waiting for {', '.join(running)} to finish")
        time.sleep(10)
    kubectl("delete", "job", *INIT_JOBS, "--ignore-not-found")


def run(*command: str) -> str:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        sys.exit(f"{' '.join(command[:3])}: {result.stderr.strip()[-2000:]}")
    return result.stdout


def create_cluster(tool: str) -> None:
    config = str(OVERLAYS / tool / "cluster.yaml")
    if tool == "kind":
        if CLUSTER not in run("kind", "get", "clusters").split():
            print("creating the kind cluster")
            run("kind", "create", "cluster", "--config", config)
        return
    if CLUSTER not in [
        found["name"] for found in json.loads(run("k3d", "cluster", "list", "-o", "json"))
    ]:
        print("creating the k3d cluster")
        # A path in the configuration file would have to be absolute, so the mount is here.
        mount = f"{ROOT}:/repo:ro@server:0"
        run("k3d", "cluster", "create", "--config", config, "--volume", mount)


def cluster_with_operators(tool: str) -> None:
    create_cluster(tool)
    # Both tools name their context after themselves; the other one's may be the current.
    run("kubectl", "config", "use-context", f"{tool}-{CLUSTER}")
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


def images(tool: str) -> dict[str, str]:
    """Build and load every local image; answers which build each tag now stands for."""
    builds = {}
    for tag, (context, dockerfile) in IMAGES.items():
        print(f"building and loading {tag}")
        run("docker", "build", "-q", "-f", dockerfile, "-t", tag, context)
        if tool == "kind":
            run("kind", "load", "docker-image", tag, "--name", CLUSTER)
        else:
            # Straight into the node; the default route keeps a second copy on the way.
            run("k3d", "image", "import", tag, "--cluster", CLUSTER, "--mode", "direct")
        builds[tag] = run("docker", "image", "inspect", "-f", "{{.Id}}", tag).strip()
    return builds


def workloads() -> dict[str, set[str]]:
    """The images every Deployment and StatefulSet runs, by `kind/name`."""
    found = json.loads(kubectl("get", "deployments,statefulsets", "-o", "json"))["items"]
    return {
        f"{item['kind'].lower()}/{item['metadata']['name']}": {
            container["image"]
            for pod in [item["spec"]["template"]["spec"]]
            for container in [*pod.get("initContainers", []), *pod["containers"]]
        }
        for item in found
    }


def outdated(
    running: dict[str, set[str]], before: dict[str, str], now: dict[str, str]
) -> list[str]:
    """What runs a local image that was built anew since its pods started.

    The tag stays `local` and is never pulled, so applying the manifests changes nothing
    for these. A build nobody recorded counts as new.
    """
    rebuilt = {tag for tag, build in now.items() if before.get(tag) != build}
    return sorted(name for name, used in running.items() if used & rebuilt)


def recorded_builds() -> dict[str, str]:
    found = kubectl("get", "configmap", LOCAL_IMAGES, "--ignore-not-found", "-o", "json")
    return json.loads(json.loads(found)["data"]["builds"]) if found.strip() else {}


def record_builds(builds: dict[str, str]) -> None:
    manifest = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": LOCAL_IMAGES, "namespace": NAMESPACE},
        "data": {"builds": json.dumps(builds, sort_keys=True)},
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(manifest))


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
            or item["status"].get("updatedReplicas", 0) < item["spec"]["replicas"]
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
    tool = sys.argv[1] if len(sys.argv) > 1 else "kind"
    if tool not in ("kind", "k3d"):
        sys.exit("usage: stackable.py [kind|k3d]")
    # Also completes one from an earlier release with the settings that came after.
    run(sys.executable, str(ROOT / "scripts" / "init_env.py"))
    env = env_file()
    differing = [name for name, value in SETTINGS.items() if env[name] != value]
    if differing:
        sys.exit(f"the manifests in deploy/stackable fix {', '.join(differing)}; .env differs")
    cluster_with_operators(tool)
    builds = images(tool)
    subprocess.run(["kubectl", "create", "namespace", NAMESPACE], capture_output=True, check=False)
    built = kubectl("kustomize", "--load-restrictor", "LoadRestrictionsNone", str(OVERLAYS / tool))
    apply_platform_secrets(env, built)
    delete_finished_jobs()
    running = workloads()
    print(kubectl("apply", "-f", "-", stdin=built).strip())
    for name in outdated(running, recorded_builds(), builds):
        print(f"restarting {name}: its image was built anew")
        kubectl("rollout", "restart", name)
    record_builds(builds)
    wait_until_running()


if __name__ == "__main__":
    main()
