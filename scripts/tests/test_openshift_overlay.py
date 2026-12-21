"""The OpenShift overlay replaces whole lists of the base; these keep the two in step."""

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "deploy" / "stackable"
PATCHES = ROOT / "deploy" / "components" / "cluster" / "patches"
OVERLAYS = ROOT / "deploy" / "overlays"
HAVEN = ROOT / "deploy" / "clusters" / "haven"
CRC = ROOT / "deploy" / "clusters" / "crc"
PLATFORM = "/opt/platform/"


def one(path: Path, kind: str) -> dict:
    return next(d for d in yaml.safe_load_all(path.read_text()) if d and d["kind"] == kind)


def test_every_path_airflow_has_on_a_local_cluster_is_linked_on_openshift() -> None:
    base = one(BASE / "airflow.yaml", "AirflowCluster")["spec"]["clusterConfig"]
    paths = {
        mount["mountPath"].removeprefix(PLATFORM)
        for mount in base["volumeMounts"]
        if mount["mountPath"].startswith(PLATFORM)
    }
    patch = one(PATCHES / "airflow.yaml", "AirflowCluster")["spec"]
    mounted = {
        mount["mountPath"].removeprefix(PLATFORM)
        for mount in patch["clusterConfig"]["volumeMounts"]
        if mount["mountPath"].startswith(PLATFORM)
    }
    for role in ("webservers", "schedulers", "kubernetesExecutors"):
        containers = patch[role]["podOverrides"]["spec"]["initContainers"]
        script = next(c for c in containers if c["name"] == "links")["command"][-1]
        links = dict(re.findall(r"([\w./]+):([\w./]+)", script))
        linked = set(links)
        # A link leads into what git-sync swaps: the checkout's current worktree.
        assert all(target.split("/")[1] == "current" for target in links.values()), links
        assert all((ROOT / target.split("/", 2)[2]).exists() for target in links.values()), links
        assert paths <= linked | mounted, (role, paths - linked - mounted)


def test_superset_keeps_every_variable_it_has_on_a_local_cluster() -> None:
    def variables(path: Path) -> set[str]:
        pod = one(path, "SupersetCluster")["spec"]["nodes"]["podOverrides"]["spec"]
        container = next(c for c in pod["containers"] if c["name"] == "superset")
        return {variable["name"] for variable in container["env"]}

    assert variables(BASE / "superset.yaml") <= variables(PATCHES / "superset.yaml")


def render(directory: Path) -> str:
    return subprocess.run(
        ["kubectl", "kustomize", "--load-restrictor", "LoadRestrictionsNone", str(directory)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_no_cluster_overlay_keeps_what_only_a_local_cluster_has() -> None:
    # The same as a step in CI, here so that it fails before a push.
    local = "hostPath|[pP]ullPolicy: Never|[nN]odePort|localhost:9082"
    # OpenShift also refuses a group a pod picks for itself; elsewhere a volume needs one.
    found = {
        OVERLAYS / "openshift": local + "|fsGroup: 1000",
        CRC: local + "|fsGroup: 1000",
        OVERLAYS / "haven": local + "|kind: Route",
        HAVEN: local + "|kind: Route",
    }
    for directory, pattern in found.items():
        left = [line.strip() for line in render(directory).splitlines() if re.search(pattern, line)]
        assert not left, (directory.name, left)


def test_the_local_openshift_cluster_has_no_worker_and_reruns_its_jobs() -> None:
    rendered = render(CRC)
    found = [d for d in yaml.safe_load_all(rendered) if d]
    trino = next(d for d in found if d["kind"] == "TrinoCluster")
    assert "workers" not in trino["spec"]
    jobs = [d for d in found if d["kind"] == "Job"]
    assert jobs
    assert all(j["metadata"]["annotations"]["argocd.argoproj.io/hook"] == "Sync" for j in jobs)
    source = next(d for d in found if d["metadata"]["name"] == "repo-source")
    assert set(source["data"]) == {"repo", "products-ref", "platform-ref"}


def pods(rendered: str) -> dict[str, dict]:
    """The pod of every Deployment, Job and CronJob, by kind and name."""
    found = {}
    for item in filter(None, yaml.safe_load_all(rendered)):
        if item["kind"] in ("Deployment", "Job"):
            found[f"{item['kind']}/{item['metadata']['name']}"] = item["spec"]["template"]["spec"]
        if item["kind"] == "CronJob":
            job = item["spec"]["jobTemplate"]["spec"]
            found[f"CronJob/{item['metadata']['name']}"] = job["template"]["spec"]
    return found


def test_every_pod_of_the_platform_states_its_rights() -> None:
    for name, pod in pods(render(OVERLAYS / "k3d")).items():
        context = pod.get("securityContext", {})
        assert context.get("runAsNonRoot") is True, name
        assert context.get("seccompProfile") == {"type": "RuntimeDefault"}, name
        for container in pod.get("initContainers", []) + pod["containers"]:
            own = container.get("securityContext", {})
            assert own.get("allowPrivilegeEscalation") is False, (name, container["name"])
            assert own.get("capabilities") == {"drop": ["ALL"]}, (name, container["name"])


def test_on_openshift_no_pod_picks_its_own_user() -> None:
    for directory in (OVERLAYS / "openshift", CRC):
        for name, pod in pods(render(directory)).items():
            context = pod.get("securityContext", {})
            assert "runAsUser" not in context and "fsGroup" not in context, (name, context)
            assert context.get("runAsNonRoot") is True, name


def test_haven_reaches_five_services_through_an_ingress_and_trino_through_none() -> None:
    items = [item for item in yaml.safe_load_all(render(OVERLAYS / "haven")) if item]
    assert not [item for item in items if item["kind"] == "Route"]
    ingresses = {i["metadata"]["name"]: i for i in items if i["kind"] == "Ingress"}
    assert set(ingresses) == {"airflow", "superset", "dashboard", "openmetadata", "keycloak"}
    for name, ingress in ingresses.items():
        host = ingress["spec"]["rules"][0]["host"]
        assert host == f"{name}-platform.apps.cluster.invalid"
        assert ingress["spec"]["tls"] == [{"hosts": [host], "secretName": f"{name}-tls"}]
        assert "cert-manager.io/cluster-issuer" in ingress["metadata"]["annotations"]
    paths = [p["path"] for p in ingresses["keycloak"]["spec"]["rules"][0]["http"]["paths"]]
    assert paths == ["/realms/platform", "/resources"]
    let_in = {
        value
        for item in items
        if item["kind"] == "NetworkPolicy" and item["metadata"]["name"].startswith("allow-router")
        for expression in item["spec"]["podSelector"]["matchExpressions"]
        for value in expression["values"]
    }
    assert "trino" not in let_in and "coordinator" not in let_in


def test_argo_cd_gets_one_namespace_and_only_the_kinds_the_manifests_hold() -> None:
    project = one(ROOT / "deploy" / "argocd" / "project.yaml", "AppProject")["spec"]
    assert project["clusterResourceWhitelist"] == []
    assert [d["namespace"] for d in project["destinations"]] == ["platform"]
    assert len(project["sourceRepos"]) == 1 and "*" not in project["sourceRepos"][0]
    allowed = {(k["group"], k["kind"]) for k in project["namespaceResourceWhitelist"]}
    held = set()
    for directory in (CRC, HAVEN):
        for item in filter(None, yaml.safe_load_all(render(directory))):
            group = item["apiVersion"].rpartition("/")[0]
            held.add((group, item["kind"]))
            assert item["metadata"].get("namespace") == "platform", item["metadata"]["name"]
    assert allowed == held
    application = one(ROOT / "deploy" / "argocd" / "application.yaml", "Application")["spec"]
    assert application["project"] == "platform"
    assert application["syncPolicy"]["automated"]["prune"] is False


def test_nothing_leaves_the_namespace_but_what_a_policy_names() -> None:
    for overlay in ("openshift", "haven"):
        rendered = render(OVERLAYS / overlay)
        policies = {
            doc["metadata"]["name"]: doc["spec"]
            for doc in yaml.safe_load_all(rendered)
            if doc and doc["kind"] == "NetworkPolicy" and "Egress" in doc["spec"]["policyTypes"]
        }
        everyone = policies["default-deny-egress"]
        assert everyone["podSelector"] == {}
        assert everyone["egress"][0] == {"to": [{"podSelector": {}}]}
        assert {port["port"] for port in everyone["egress"][1]["ports"]} == {53, 5353}
        for name in ("allow-egress-internet", "allow-egress-internet-operated"):
            (rule,) = policies[name]["egress"]
            assert rule["ports"] == [{"protocol": "TCP", "port": 443}]
            assert "10.0.0.0/8" in rule["to"][0]["ipBlock"]["except"]
        labelled = set()
        for item in filter(None, yaml.safe_load_all(rendered)):
            spec = item.get("spec", {})
            template = spec.get("jobTemplate", {}).get("spec", spec).get("template", {})
            if template.get("metadata", {}).get("labels", {}).get("egress.platform/internet"):
                labelled.add(item["metadata"]["name"])
        assert labelled == {"access-sync", "dashboard", "catalog-init", "superset-sync"}
