import openshift
import pytest

RENDERED = """\
data:
  platform-ref: 0000000000000000000000000000000000000000
  products-ref: main
  repo: https://example.test/platform
kind: ConfigMap
---
host: airflow-platform.apps.cluster.invalid
image: opensource-stackable-openmetadata/airflow-stackable:local
"""
IMAGES = {"opensource-stackable-openmetadata/airflow-stackable:local": "registry/platform/a:1"}
COMMIT = "a" * 40


def test_the_repository_and_branch_come_from_the_manifests() -> None:
    assert openshift.repo_source(RENDERED) == ("https://example.test/platform", "main")


def test_a_manifest_without_a_branch_is_refused() -> None:
    with pytest.raises(SystemExit):
        openshift.repo_source("data:\n  repo: https://example.test/platform\n")


def test_the_remote_head_is_that_of_the_branch_itself() -> None:
    listing = f"{'b' * 40}\trefs/heads/main-old\n{COMMIT}\trefs/heads/main\n"
    assert openshift.remote_head(listing, "main") == COMMIT
    assert openshift.remote_head(listing, "release") is None


def test_everything_the_cluster_knows_is_filled_in() -> None:
    filled = openshift.fill_in(RENDERED, "apps.example.test", COMMIT, IMAGES)
    assert f"platform-ref: {COMMIT}" in filled
    assert "airflow-platform.apps.example.test" in filled
    assert "image: registry/platform/a:1" in filled


def test_an_image_that_was_not_pushed_stops_the_deployment() -> None:
    with pytest.raises(SystemExit):
        openshift.fill_in(RENDERED, "apps.example.test", COMMIT, {})


def test_a_pushed_image_is_named_after_its_content() -> None:
    local = "opensource-stackable-openmetadata/airflow-stackable:local"
    assert openshift.pushed_name(local, "abc", "reg") == "reg/platform/airflow-stackable:abc"


def plan(name: str, versions: list[str], approved: bool = False) -> dict:
    return {
        "metadata": {"name": name},
        "spec": {"approved": approved, "clusterServiceVersionNames": versions},
    }


def test_only_plans_of_exactly_the_wanted_release_are_approved() -> None:
    wanted = {"trino-operator.v1", "opa-operator.v1"}
    plans = [
        plan("exact", ["trino-operator.v1"]),
        plan("newer", ["trino-operator.v2"]),
        plan("lookalike", ["evil-trino-operator.v1"]),
        plan("mixed", ["opa-operator.v1", "other-operator.v1"]),
        plan("done", ["opa-operator.v1"], approved=True),
    ]
    assert openshift.plans_to_approve(plans, wanted) == ["exact"]


def workload(name: str, replicas: int, ready: int, updated: int) -> dict:
    return {
        "metadata": {"name": name},
        "spec": {"replicas": replicas},
        "status": {"readyReplicas": ready, "updatedReplicas": updated},
    }


def test_a_rollout_is_finished_when_jobs_succeeded_and_new_pods_are_ready() -> None:
    jobs = [
        {"metadata": {"name": "s3-init"}, "status": {"succeeded": 1}},
        {"metadata": {"name": "catalog-init"}, "status": {"active": 1}},
    ]
    sets = [
        workload("keycloak", 1, 1, 1),
        workload("trino-worker-default", 1, 0, 1),
        workload("postgres", 1, 1, 0),
    ]
    assert openshift.unfinished(jobs, sets) == [
        "job/catalog-init",
        "postgres",
        "trino-worker-default",
    ]


def test_the_architecture_is_the_one_all_nodes_share() -> None:
    assert openshift.architecture("arm64 arm64") == "arm64"


def test_nodes_of_two_architectures_need_a_choice() -> None:
    with pytest.raises(SystemExit):
        openshift.architecture("arm64 amd64")


def test_only_openshift_pulls_from_another_address_than_it_was_pushed_to() -> None:
    assert openshift.pulled_from("registry.example", openshift=False) == "registry.example"
    assert openshift.pulled_from("registry.example", openshift=True) == openshift.INTERNAL_REGISTRY


def test_what_another_cluster_cannot_be_asked_must_be_given() -> None:
    assert openshift.given("apps.example", "--domain", "the domain") == "apps.example"
    with pytest.raises(SystemExit, match="--domain"):
        openshift.given(None, "--domain", "the domain")
