"""The OpenShift overlay replaces whole lists of the base; these keep the two in step."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "deploy" / "stackable"
PATCHES = ROOT / "deploy" / "overlays" / "openshift" / "patches"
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
