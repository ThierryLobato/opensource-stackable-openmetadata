"""A part of the platform gets the settings its manifests read, and no others."""

import json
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


def job(name: str, **status: int) -> dict:
    return {"metadata": {"name": name}, "status": status}


def test_an_init_job_that_still_runs_is_waited_for_and_not_removed() -> None:
    jobs = [
        job("postgres-init", succeeded=1),
        job("s3-init", failed=1),
        job("catalog-init", active=1),
        job("superset-sync", active=1, failed=2),
        job("access-sync-29001122", active=1),
    ]
    assert stackable.at_work(jobs) == ["catalog-init", "superset-sync"]
    assert stackable.at_work([]) == []


def test_only_what_runs_a_rebuilt_image_restarts() -> None:
    running = {
        "deployment/dashboard": {"streamlit:local"},
        "deployment/postgres": {"postgres:local"},
        "statefulset/airflow-scheduler-default": {"airflow:local", "git-sync:v4"},
        "deployment/keycloak": {"keycloak:26.8.2"},
    }
    before = {"streamlit:local": "a", "postgres:local": "b", "airflow:local": "c"}
    now = before | {"streamlit:local": "a2"}
    assert stackable.outdated(running, before, now) == ["deployment/dashboard"]
    assert stackable.outdated(running, before, before) == []


def test_a_build_nobody_recorded_counts_as_new() -> None:
    running = {"deployment/dashboard": {"streamlit:local"}, "deployment/s3": {"silo:1"}}
    assert stackable.outdated(running, {}, {"streamlit:local": "a"}) == ["deployment/dashboard"]
    assert stackable.outdated({}, {}, {"streamlit:local": "a"}) == []


def held(named: dict[str, str], unnamed: int = 0) -> list[dict]:
    return [
        *({"id": build, "repoTags": [name], "repoDigests": []} for name, build in named.items()),
        *({"id": f"sha256:earlier{n}", "repoTags": [], "repoDigests": []} for n in range(unnamed)),
    ]


def test_only_an_image_some_node_does_not_have_as_built_is_loaded() -> None:
    builds = {"streamlit:local": "a", "postgres:local": "b", "airflow:local": "c"}
    another = {"streamlit:local": "a", "postgres:local": "before"}
    assert stackable.to_load(builds, [builds, another], reload=False) == [
        "postgres:local",
        "airflow:local",
    ]
    assert stackable.to_load(builds, [builds, builds], reload=False) == []
    assert stackable.to_load(builds, [{}], reload=False) == list(builds)
    assert stackable.to_load(builds, [builds], reload=True) == list(builds)


def test_only_an_image_without_a_name_is_an_earlier_build() -> None:
    found = [
        *held({"docker.io/opensource-stackable-openmetadata/postgres:local": "sha256:b"}, 2),
        {"id": "sha256:pulled", "repoTags": [], "repoDigests": ["quay.io/keycloak@sha256:1"]},
    ]
    assert stackable.untagged(found) == ["sha256:earlier0", "sha256:earlier1"]
    assert stackable.tagged(found) == {
        "opensource-stackable-openmetadata/postgres:local": "sha256:b"
    }


def df(available_kb: int) -> str:
    return (
        "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
        f"overlay 61202244 48619980 {available_kb} 84% /\n"
    )


def test_free_space_is_read_from_what_df_reports() -> None:
    assert round(stackable.free_gb(df(9440940)), 1) == 9.0


class Commands:
    """Stands in for the commands of a deployment and keeps which were given."""

    def __init__(self, free_kb: int, builds: dict[str, str]) -> None:
        self.given: list[tuple[str, ...]] = []
        self.free_kb, self.builds = free_kb, builds
        self.node = held({f"docker.io/{tag}": build for tag, build in builds.items()}, 1)

    def run(self, *command: str) -> str:
        self.given.append(command)
        if command[:3] == ("kubectl", "get", "nodes"):
            return "k3d-platform-server-0"
        if "crictl" in command:
            return json.dumps({"images": self.node})
        if "df" in command:
            return df(self.free_kb)
        if command[:3] == ("docker", "image", "inspect"):
            return f"{self.builds[command[-1]]}\n"
        return ""

    def started(self, *words: str) -> list[tuple[str, ...]]:
        return [command for command in self.given if command[: len(words)] == words]


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch) -> Commands:
    builds = {tag: f"build-of-{tag}" for tag in stackable.IMAGES}
    found = Commands(40 * 1024**2, builds)
    monkeypatch.setattr(stackable, "run", found.run)
    monkeypatch.setattr(
        stackable.subprocess, "run", lambda command, **_: found.given.append(tuple(command))
    )
    return found


def test_an_image_the_cluster_has_as_built_is_not_loaded_again(commands: Commands) -> None:
    assert stackable.images("k3d") == commands.builds
    assert len(commands.started("docker", "build")) == len(stackable.IMAGES)
    assert commands.started("k3d", "image", "import") == []
    assert commands.started("kind", "load") == []


def test_a_new_build_and_an_image_the_node_lost_are_loaded(commands: Commands) -> None:
    rebuilt, lost, *_ = stackable.IMAGES
    commands.builds = commands.builds | {rebuilt: "a new build"}
    commands.node = [image for image in commands.node if image["repoTags"] != [f"docker.io/{lost}"]]
    stackable.images("k3d")
    assert [command[3] for command in commands.started("k3d", "image", "import")] == [rebuilt, lost]


def test_a_build_loaded_by_a_run_that_broke_off_is_replaced(
    commands: Commands, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The node has a build nobody recorded, and what was recorded is built again."""
    left_behind, *_ = stackable.IMAGES
    monkeypatch.setattr(stackable, "recorded_builds", lambda: dict(commands.builds))
    for image in commands.node:
        if image["repoTags"] == [f"docker.io/{left_behind}"]:
            image["id"] = "the build of the run that broke off"
    stackable.images("k3d")
    assert [command[3] for command in commands.started("k3d", "image", "import")] == [left_behind]


def test_reload_loads_every_image_whatever_the_cluster_has(commands: Commands) -> None:
    stackable.images("kind", reload=True)
    assert [command[3] for command in commands.started("kind", "load")] == list(stackable.IMAGES)


def test_earlier_builds_leave_the_node_before_anything_is_loaded(commands: Commands) -> None:
    commands.builds = {tag: "a new build" for tag in commands.builds}
    stackable.images("k3d")
    removal = ("docker", "exec", "k3d-platform-server-0", "crictl", "rmi", "sha256:earlier0")
    assert commands.started("docker", "exec", "k3d-platform-server-0", "crictl", "rmi") == [removal]
    assert commands.given.index(removal) < commands.given.index(
        commands.started("k3d", "image", "import")[0]
    )


def test_a_disk_that_is_nearly_full_stops_it_before_anything_is_built(commands: Commands) -> None:
    commands.free_kb = (stackable.MIN_FREE_GB - 1) * 1024**2
    with pytest.raises(SystemExit, match=f"11.0 GB free.*takes {stackable.MIN_FREE_GB} GB"):
        stackable.images("k3d", reload=True)
    assert commands.started("docker", "build") == []
    assert commands.started("k3d", "image", "import") == []
