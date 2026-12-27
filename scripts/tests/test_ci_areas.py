from pathlib import Path

import ci_areas
import yaml

ROOT = Path(__file__).resolve().parents[2]


def wanted(*paths: str) -> set[str]:
    return {name for name, on in ci_areas.areas(list(paths)).items() if on}


def test_a_change_to_the_docs_starts_no_job_of_its_own() -> None:
    assert wanted("README.md", "docs/access.md", "docs/adr/0021-x.md") == set()


def test_a_product_is_linted_built_and_run() -> None:
    assert wanted("products/sales/orders/product.yml") == {"contracts", "images", "stack"}


def test_the_access_rules_are_tested_and_run_in_the_platform() -> None:
    assert wanted("platform/opa/trino.rego") == {"policy", "images", "stack"}


def test_a_manifest_is_rendered_and_nothing_is_started_for_it() -> None:
    assert wanted("deploy/overlays/haven/ingress.yaml") == {"images"}


def test_a_shell_script_is_checked_wherever_it_is() -> None:
    assert "static" in wanted("platform/s3/init.sh")


def test_a_change_to_ci_or_the_tooling_runs_everything() -> None:
    for path in (".github/workflows/ci.yml", "scripts/ci_areas.py", "uv.lock"):
        assert wanted(path) == set(ci_areas.AREAS)


def test_a_name_that_only_starts_like_a_file_is_another_file() -> None:
    assert wanted("docker-compose.yml.md") == set()


def test_every_job_of_ci_is_decided_here_or_always_runs() -> None:
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    always = {"changes", "checks", "passed"}
    assert set(jobs) - always == set(ci_areas.AREAS)
    for name in ci_areas.AREAS:
        assert jobs[name]["if"] == f"needs.changes.outputs.{name} == 'true'"
        assert "changes" in jobs[name]["needs"]
    assert set(jobs["passed"]["needs"]) == set(jobs) - {"passed"}


def test_what_a_run_is_about_reaches_a_script_through_its_environment() -> None:
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    scripts = [step["run"] for job in jobs.values() for step in job["steps"] if "run" in step]
    assert scripts and not [script for script in scripts if "${{" in script]


def test_no_push_to_main_waits_where_the_next_one_would_replace_it() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    assert "github.sha" in workflow["concurrency"]["group"]
