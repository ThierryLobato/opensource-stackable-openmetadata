"""Bring the platform up on a cluster that is no local one: OpenShift, or any other.

On OpenShift as the user logged in with oc; elsewhere as the user kubectl is, with docker
logged in to the registry, and with --domain and --registry given. There the overlay is
deploy/overlays/haven and --admin does not apply: an administrator installs the Stackable
operators and makes the namespace.

    uv run poe openshift --admin      once, as a cluster administrator: the Stackable
                                      operators, the project, its quota and limit range
    uv run poe openshift              as an administrator of the project: build and push
                                      the images, apply the manifests
    uv run poe openshift --cluster crc    for a cluster Argo CD deploys to: build and push
                                      the images, and write the manifests, filled in, to
                                      deploy/clusters/crc/rendered for a commit

Without --admin it reads nothing outside the project when told where things are:
--domain for the domain of the cluster's Routes, --registry for the address the image
registry has outside the cluster, --arch for the architecture of its nodes. Left out, each
is looked up, which the cluster may refuse.

Needs Docker, oc and kubectl. The pods take the repository's files from the repository in
deploy/overlays/openshift: the platform's own code at the commit built here, which must be
in the branch there. Safe to repeat. Secrets go from .env into Kubernetes Secrets, never
into a manifest.
"""

import argparse
import json
import re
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
CLUSTERS = ROOT / "deploy" / "clusters"
RENDERED = "rendered/platform.yaml"
WRITTEN = "deploy/clusters/*/rendered"
ADMIN = OVERLAY / "admin"
OPERATOR_NAMESPACE = "stackable-operators"
# What the overlay holds in place of what only the cluster or this run knows.
DOMAIN_PLACEHOLDER = "apps.cluster.invalid"
COMMIT_PLACEHOLDER = "0" * 40
LOCAL_TAG = ":local"
INTERNAL_REGISTRY = "image-registry.openshift-image-registry.svc:5000"
API_GROUPS = ("airflow", "trino", "superset", "opa")
ROUTED = ("airflow", "superset", "dashboard", "openmetadata", "keycloak")
WAIT_SECONDS = 900


def cluster(*args: str) -> str:
    """kubectl outside the platform's namespace."""
    return run("kubectl", *args)


def on_openshift() -> bool:
    """Whether the cluster kubectl points at is OpenShift: it knows Routes."""
    found = subprocess.run(
        ["kubectl", "api-resources", "--api-group=route.openshift.io", "-o", "name"],
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode:
        sys.exit("no cluster answers; log in to it first")
    return bool(found.stdout.strip())


def logged_in() -> None:
    if subprocess.run(["oc", "whoami"], capture_output=True, check=False).returncode:
        sys.exit("log in to the cluster first: oc login")


def pulled_from(registry: str, openshift: bool) -> str:
    """Where a pod finds a pushed image: OpenShift's registry has another address inside."""
    return INTERNAL_REGISTRY if openshift else registry


def given(value: str | None, flag: str, what: str) -> str:
    if not value:
        sys.exit(f"pass {what} with {flag}; only OpenShift can be asked for it")
    return value


def repo_source(rendered: str) -> tuple[str, str]:
    """The repository and the branch of the products, as the manifests name them."""
    found = {
        key: re.search(rf"^  {key}: (\S+)$", rendered, re.MULTILINE)
        for key in ("repo", "products-ref")
    }
    missing = [key for key, match in found.items() if match is None]
    if missing:
        sys.exit(f"the overlay names no {' or '.join(missing)} in repo-source")
    return found["repo"][1], found["products-ref"][1]


def remote_head(listing: str, ref: str) -> str | None:
    """The commit a branch is at, from the output of git ls-remote."""
    for line in listing.splitlines():
        commit, _, name = line.partition("\t")
        if name == f"refs/heads/{ref}":
            return commit
    return None


def pushed_commit(repo: str, ref: str) -> str:
    """The commit to deploy: the working tree's, when the pods can fetch it too."""
    commit = run("git", "rev-parse", "HEAD").strip()
    if run("git", "status", "--porcelain").strip():
        sys.exit("commit first: the images are built from the working tree, the pods take a commit")
    head = remote_head(run("git", "ls-remote", repo, f"refs/heads/{ref}"), ref)
    if head is None:
        sys.exit(f"{repo} has no branch {ref}")
    known = subprocess.run(["git", "cat-file", "-e", head], capture_output=True, check=False)
    contained = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, head], capture_output=True, check=False
    )
    if known.returncode or contained.returncode:
        sys.exit(f"push first: {commit[:12]} is not in {ref} of {repo}, where the pods take it")
    # Writing the manifests for Argo CD is itself a commit; it changes no code, so the
    # code stays named after the last commit that did.
    return run("git", "log", "-1", "--format=%H", "--", ".", f":(exclude){WRITTEN}").strip()


def plans_to_approve(plans: list[dict], wanted: set[str]) -> list[str]:
    """Install plans that install nothing but the release the manifests are written for."""
    return [
        plan["metadata"]["name"]
        for plan in plans
        if not plan["spec"]["approved"]
        and set(plan["spec"]["clusterServiceVersionNames"]) <= wanted
    ]


def subscribe_operators() -> None:
    print(cluster("apply", "-f", str(ADMIN / "operators.yaml")).strip())
    wanted = {f"{name}-operator.v{STACKABLE}" for name in OPERATORS}
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        plans = json.loads(cluster("get", "installplans", "-n", OPERATOR_NAMESPACE, "-o", "json"))
        for name in plans_to_approve(plans["items"], wanted):
            print(f"approving install plan {name}")
            approval = '{"spec":{"approved":true}}'
            cluster(
                "patch",
                "installplan",
                name,
                "-n",
                OPERATOR_NAMESPACE,
                "--type",
                "merge",
                "-p",
                approval,
            )
        csvs = json.loads(cluster("get", "csv", "-n", OPERATOR_NAMESPACE, "-o", "json"))["items"]
        done = {c["metadata"]["name"] for c in csvs if c["status"].get("phase") == "Succeeded"}
        if wanted <= done:
            print("operators installed")
            return
        if time.monotonic() > deadline:
            missing = ", ".join(sorted(wanted - done))
            sys.exit(f"not installed after {WAIT_SECONDS // 60} minutes: {missing}")
        time.sleep(15)


def as_cluster_admin() -> None:
    """What a project administrator may not do; everything else is left to that role."""
    subscribe_operators()
    subprocess.run(["oc", "new-project", NAMESPACE], capture_output=True, check=False)
    print(cluster("apply", "-f", str(ADMIN / "quota.yaml")).strip())
    print(
        f"done. Give the deployer the role admin on the project {NAMESPACE}, and the domain "
        "of the Routes and the registry's address if it may not look them up."
    )


def operators_present() -> None:
    missing = [
        group
        for group in API_GROUPS
        if not cluster("api-resources", f"--api-group={group}.stackable.tech", "-o", "name").strip()
    ]
    if missing:
        sys.exit(f"no Stackable operator for {', '.join(missing)}; a cluster admin runs --admin")


def lookup(what: str, flag: str, *args: str) -> str:
    found = subprocess.run(["kubectl", *args], capture_output=True, text=True, check=False)
    if found.returncode or not found.stdout.strip():
        sys.exit(f"cannot read {what} from the cluster; pass it with {flag}")
    return found.stdout.strip()


def image_tags() -> dict[str, str]:
    """A tag per image from what it is built from, so an unchanged image keeps its name."""
    return {
        local: run("git", "rev-parse", f"HEAD:{context}").strip()[:12]
        for local, (context, _) in IMAGES.items()
    }


def pushed_name(local: str, tag: str, registry: str) -> str:
    name = local.split("/")[1].removesuffix(LOCAL_TAG)
    return f"{registry}/{NAMESPACE}/{name}:{tag}"


def architecture(reported: str) -> str:
    """The one architecture of the cluster's nodes, from what each node reports."""
    found = set(reported.split())
    if len(found) != 1:
        sys.exit(f"the nodes report {sorted(found) or 'no architecture'}; pass one with --arch")
    return found.pop()


def push_images(registry: str, arch: str, openshift: bool) -> dict[str, str]:
    """Build for the cluster's architecture and push; on OpenShift into its image streams."""
    if openshift:
        token = run("oc", "whoami", "-t").strip()
        # The registry reads the token alone; a user's name may hold what docker refuses.
        login = subprocess.run(
            ["docker", "login", "-u", "token", "--password-stdin", registry],
            input=token,
            capture_output=True,
            text=True,
            check=False,
        )
        if login.returncode:
            sys.exit(f"docker login {registry}: {login.stderr.strip()}")
    names = {}
    try:
        for local, tag in image_tags().items():
            context, dockerfile = IMAGES[local]
            pushed = pushed_name(local, tag, registry)
            print(f"building and pushing {pushed}")
            run(
                "docker", "build", "-q", "--platform", f"linux/{arch}", "-f", dockerfile,
                "-t", pushed, context,
            )  # fmt: skip
            run("docker", "push", "-q", pushed)
            names[local] = pushed_name(local, tag, pulled_from(registry, openshift))
    finally:
        if openshift:
            # The token is not left behind in docker's configuration.
            subprocess.run(["docker", "logout", registry], capture_output=True, check=False)
    return names


def fill_in(rendered: str, domain: str, commit: str, images: dict[str, str]) -> str:
    """The manifests with what only this cluster and this run know."""
    filled = rendered.replace(DOMAIN_PLACEHOLDER, domain).replace(COMMIT_PLACEHOLDER, commit)
    for local, pushed in images.items():
        filled = filled.replace(local, pushed)
    left = [
        line.strip()
        for line in filled.splitlines()
        if DOMAIN_PLACEHOLDER in line or COMMIT_PLACEHOLDER in line or LOCAL_TAG in line
    ]
    if left:
        sys.exit("not filled in, so nothing is applied:\n  " + "\n  ".join(left[:5]))
    return filled


def unfinished(jobs: list[dict], sets: list[dict]) -> list[str]:
    """Jobs that have not succeeded, and operated sets short of ready pods."""
    return sorted(
        [f"job/{job['metadata']['name']}" for job in jobs if not job["status"].get("succeeded")]
        + [
            item["metadata"]["name"]
            for item in sets
            if item["status"].get("readyReplicas", 0) < item["spec"]["replicas"]
            or item["status"].get("updatedReplicas", 0) < item["spec"]["replicas"]
        ]
    )


def wait_until_finished() -> None:
    """After the pods run: every job done and every pod of the new revision, workers too."""
    wait_until_running()
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        found = json.loads(kubectl("get", "jobs", "-o", "json"))["items"]
        # A CronJob's rounds come and go; the jobs of the manifests have no owner.
        jobs = [job for job in found if not job["metadata"].get("ownerReferences")]
        sets = json.loads(kubectl("get", "deployments,statefulsets", "-o", "json"))["items"]
        failed = [
            job["metadata"]["name"]
            for job in jobs
            if job["status"].get("failed") and not job["status"].get("active")
        ]
        if failed:
            sys.exit(f"failed: {', '.join(failed)}; see kubectl logs job/<name> -n {NAMESPACE}")
        waiting = unfinished(jobs, sets)
        if not waiting:
            return
        if time.monotonic() > deadline:
            sys.exit(f"not finished after {WAIT_SECONDS // 60} minutes: {', '.join(waiting)}")
        print(f"waiting for {', '.join(waiting)}")
        time.sleep(20)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--admin", action="store_true", help="the cluster administrator's part")
    parser.add_argument("--domain", help="the domain of the cluster's Routes, as in apps.<...>")
    parser.add_argument("--registry", help="the image registry's address outside the cluster")
    parser.add_argument("--arch", help="the architecture of the cluster's nodes: amd64 or arm64")
    parser.add_argument(
        "--cluster", help="a directory in deploy/clusters: write its manifests, apply nothing"
    )
    return parser.parse_args()


def main() -> None:
    args = arguments()
    openshift = on_openshift()
    if openshift:
        logged_in()
    if args.admin:
        if not openshift:
            sys.exit("--admin is for OpenShift; elsewhere see docs/haven.md for what to prepare")
        as_cluster_admin()
        return
    overlay = OVERLAY if openshift else OVERLAYS / "haven"
    source = CLUSTERS / args.cluster if args.cluster else overlay
    if not (source / "kustomization.yaml").exists():
        sys.exit(f"no kustomization in {source.relative_to(ROOT)}")
    rendered = kubectl("kustomize", "--load-restrictor", "LoadRestrictionsNone", str(source))
    commit = pushed_commit(*repo_source(rendered))
    # Also completes one from an earlier release with the settings that came after.
    run(sys.executable, str(ROOT / "scripts" / "init_env.py"))
    env = env_file()
    differing = [name for name, value in SETTINGS.items() if env[name] != value]
    if differing:
        sys.exit(f"the manifests in deploy/stackable fix {', '.join(differing)}; .env differs")
    operators_present()
    if not openshift:
        domain = given(args.domain, "--domain", "the domain the services get their names under")
        registry = given(args.registry, "--registry", "the registry the cluster pulls from")
    domain = args.domain or lookup(
        "the domain of the Routes",
        "--domain",
        "get", "ingresses.config.openshift.io", "cluster", "-o", "jsonpath={.spec.domain}",
    )  # fmt: skip
    registry = args.registry or lookup(
        "the image registry's route (an admin exposes it with defaultRoute: true)",
        "--registry",
        "get", "route", "default-route", "-n", "openshift-image-registry",
        "-o", "jsonpath={.spec.host}",
    )  # fmt: skip
    arch = args.arch or architecture(
        lookup(
            "the architecture of the nodes",
            "--arch",
            "get",
            "nodes",
            "-o",
            "jsonpath={.items[*].status.nodeInfo.architecture}",
        )  # fmt: skip
    )
    images = push_images(registry, arch, openshift)
    filled = fill_in(rendered, domain, commit, images)
    apply_platform_secrets(env, filled)
    if args.cluster:
        # Argo CD applies what is in the repository: the manifests go there, not to the cluster.
        target = source / RENDERED
        target.parent.mkdir(exist_ok=True)
        target.write_text(filled)
        print(f"wrote {target.relative_to(ROOT)}: commit and push it, and Argo CD deploys it")
        return
    delete_finished_jobs()
    print(kubectl("apply", "-f", "-", stdin=filled).strip())
    wait_until_finished()
    print(f"runs the platform's code at {commit[:12]}")
    for name in ROUTED:
        print(f"{name}: https://{name}-{NAMESPACE}.{domain}")


if __name__ == "__main__":
    main()
