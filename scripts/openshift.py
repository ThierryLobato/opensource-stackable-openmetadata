"""Bring the platform up on an OpenShift cluster, as the user logged in with oc.

    uv run poe openshift                  build and push the images, apply the manifests
    uv run poe openshift --operators      first subscribe to the Stackable operators

Needs Docker, oc and kubectl, and a login with the rights of a project administrator;
--operators needs a cluster administrator. Pods take the repository's files from the
branch in deploy/overlays/openshift, so the commit built here must be pushed there.
Safe to repeat. Secrets go from .env into Kubernetes Secrets, never into a manifest.
"""

import json
import subprocess
import sys
import time

from stackable import (
    IMAGES,
    NAMESPACE,
    OPERATORS,
    OVERLAYS,
    ROOT,
    SETTINGS,
    STACKABLE,
    apply_platform_secrets,
    delete_finished_jobs,
    env_file,
    kubectl,
    run,
    wait_until_running,
)

OVERLAY = OVERLAYS / "openshift"
SUBSCRIPTIONS = OVERLAY / "operators" / "operators.yaml"
OPERATOR_NAMESPACE = "stackable-operators"
# What the overlay holds in place of what only the cluster knows.
DOMAIN_PLACEHOLDER = "apps.cluster.invalid"
INTERNAL_REGISTRY = "image-registry.openshift-image-registry.svc:5000"
CRDS = (
    "airflowclusters.airflow.stackable.tech",
    "trinoclusters.trino.stackable.tech",
    "supersetclusters.superset.stackable.tech",
    "opaclusters.opa.stackable.tech",
)
WAIT_SECONDS = 900


def cluster(*args: str) -> str:
    """kubectl outside the platform's namespace."""
    return run("kubectl", *args)


def logged_in() -> None:
    if subprocess.run(["oc", "whoami"], capture_output=True, check=False).returncode:
        sys.exit("log in to the cluster first: oc login")


def pushed_commit() -> str:
    commit = run("git", "rev-parse", "HEAD").strip()
    if run("git", "status", "--porcelain").strip():
        sys.exit("commit first: the images are built from the working tree, the pods take a branch")
    if not run("git", "branch", "-r", "--contains", commit).strip():
        sys.exit("push first: the pods take the repository's files from the remote branch")
    return commit[:12]


def subscribe_operators() -> None:
    """Subscribe, then approve only the install plans of the release the manifests need."""
    print(cluster("apply", "-f", str(SUBSCRIPTIONS)).strip())
    wanted = f".v{STACKABLE}"
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        plans = json.loads(cluster("get", "installplans", "-n", OPERATOR_NAMESPACE, "-o", "json"))[
            "items"
        ]
        for plan in plans:
            names = plan["spec"]["clusterServiceVersionNames"]
            if not plan["spec"]["approved"] and all(name.endswith(wanted) for name in names):
                print(f"approving {', '.join(names)}")
                cluster(
                    "patch",
                    "installplan",
                    plan["metadata"]["name"],
                    "-n",
                    OPERATOR_NAMESPACE,
                    "--type",
                    "merge",
                    "-p",
                    '{"spec":{"approved":true}}',
                )
        csvs = json.loads(cluster("get", "csv", "-n", OPERATOR_NAMESPACE, "-o", "json"))["items"]
        done = [c for c in csvs if c["status"].get("phase") == "Succeeded"]
        if len(done) >= len(OPERATORS):
            print("operators installed")
            return
        if time.monotonic() > deadline:
            sys.exit(f"operators not installed after {WAIT_SECONDS // 60} minutes")
        time.sleep(15)


def operators_present() -> None:
    found = cluster("get", "crd", "-o", "name")
    missing = [
        crd for crd in CRDS if f"customresourcedefinition.apiextensions.k8s.io/{crd}" not in found
    ]
    if missing:
        sys.exit(f"no Stackable operators ({', '.join(missing)}); a cluster admin runs --operators")


def push_images(commit: str) -> dict[str, str]:
    """Build for the cluster's architecture and push into the namespace's image streams."""
    host = cluster(
        "get",
        "route",
        "default-route",
        "-n",
        "openshift-image-registry",
        "-o",
        "jsonpath={.spec.host}",
    ).strip()
    if not host:
        sys.exit("the image registry has no route; an admin exposes it with defaultRoute: true")
    token = run("oc", "whoami", "-t").strip()
    user = run("oc", "whoami").strip()
    login = subprocess.run(
        ["docker", "login", "-u", user, "--password-stdin", host],
        input=token,
        capture_output=True,
        text=True,
        check=False,
    )
    if login.returncode:
        sys.exit(f"docker login {host}: {login.stderr.strip()}")
    names = {}
    for local, (context, dockerfile) in IMAGES.items():
        name = local.split("/")[1].split(":")[0]
        pushed = f"{host}/{NAMESPACE}/{name}:{commit}"
        print(f"building and pushing {name}:{commit}")
        run(
            "docker",
            "build",
            "-q",
            "--platform",
            "linux/amd64",
            "-f",
            dockerfile,
            "-t",
            pushed,
            context,
        )
        run("docker", "push", "-q", pushed)
        names[local] = f"{INTERNAL_REGISTRY}/{NAMESPACE}/{name}:{commit}"
    return names


def main() -> None:
    logged_in()
    commit = pushed_commit()
    if not (ROOT / ".env").exists():
        run(sys.executable, str(ROOT / "scripts" / "init_env.py"))
    env = env_file()
    differing = [name for name, value in SETTINGS.items() if env[name] != value]
    if differing:
        sys.exit(f"the manifests in deploy/stackable fix {', '.join(differing)}; .env differs")
    if "--operators" in sys.argv[1:]:
        subscribe_operators()
    operators_present()
    domain = cluster(
        "get", "ingresses.config.openshift.io", "cluster", "-o", "jsonpath={.spec.domain}"
    ).strip()
    subprocess.run(["oc", "new-project", NAMESPACE], capture_output=True, check=False)
    images = push_images(commit)
    apply_platform_secrets(env)
    delete_finished_jobs()
    built = kubectl("kustomize", "--load-restrictor", "LoadRestrictionsNone", str(OVERLAY))
    built = built.replace(DOMAIN_PLACEHOLDER, domain)
    for local, pushed in images.items():
        built = built.replace(local, pushed)
    print(kubectl("apply", "-f", "-", stdin=built).strip())
    wait_until_running()
    for name in ("airflow", "superset", "dashboard", "openmetadata", "keycloak"):
        print(f"{name}: https://{name}-{NAMESPACE}.{domain}")


if __name__ == "__main__":
    main()
