"""The health check visits a container once where one visit answers several checks."""

import json
import subprocess
from pathlib import Path

import health
import pytest


@pytest.fixture
def visits(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    made: list[tuple[str, ...]] = []
    answers = {
        "airflow-scheduler": "a warning of Airflow\n"
        + json.dumps({target: target != "spark" for target in health.DBT_TARGETS}),
        "postgres": "airflow\n",
    }

    def compose(service: str, *command: str) -> subprocess.CompletedProcess[str]:
        made.append((service, *command))
        return subprocess.CompletedProcess(command, 0, stdout=answers[service], stderr="")

    monkeypatch.setattr(health, "compose", compose)
    return made


def test_every_dbt_target_has_its_own_outcome_from_one_visit(
    visits: list[tuple[str, ...]],
) -> None:
    outcomes = {name: check() for name, check in health.dbt_checks()}
    assert outcomes == {f"dbt target {target}": target != "spark" for target in health.DBT_TARGETS}
    assert [visit[0] for visit in visits] == ["airflow-scheduler"]
    assert visits[0][-len(health.DBT_TARGETS) :] == health.DBT_TARGETS


def test_no_dbt_target_passes_when_the_identities_cannot_be_fetched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed = subprocess.CompletedProcess([], 1, stdout="", stderr="no connection domain_sales")
    monkeypatch.setattr(health, "compose", lambda *command: failed)
    assert [check() for _, check in health.dbt_checks()] == [False] * len(health.DBT_TARGETS)


@pytest.mark.parametrize(
    "printed",
    ["Traceback: password=hunter2", '["duckdb"]', "true", '{"duckdb": true'],
)
def test_no_dbt_target_passes_and_nothing_is_shown_when_the_answer_is_not_the_outcomes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], printed: str
) -> None:
    answered = subprocess.CompletedProcess([], 0, stdout=f"{printed}\n", stderr=printed)
    monkeypatch.setattr(health, "compose", lambda *command: answered)
    assert [check() for _, check in health.dbt_checks()] == [False] * len(health.DBT_TARGETS)
    assert capsys.readouterr() == ("", "")


def test_the_identities_are_listed_once_and_nothing_of_them_is_printed() -> None:
    script = health.DBT_AS_DOMAIN
    assert script.count('connections("list")') == 1
    assert [line for line in script.splitlines() if line.startswith("print(")] == [
        "print(json.dumps(reached))"
    ]
    compile(script, "DBT_AS_DOMAIN", "exec")


@pytest.mark.parametrize(
    ("reached", "confined"),
    [("airflow\n", True), ("airflow\nkeycloak\n", False), ("keycloak\n", False), ("", False)],
)
def test_a_role_is_confined_when_it_reaches_its_own_database_alone(
    monkeypatch: pytest.MonkeyPatch, reached: str, confined: bool
) -> None:
    visits: list[tuple[str, ...]] = []

    def compose(service: str, *command: str) -> subprocess.CompletedProcess[str]:
        visits.append((service, *command))
        return subprocess.CompletedProcess(command, 0, stdout=reached, stderr="")

    monkeypatch.setattr(health, "compose", compose)
    assert health.role_is_confined("airflow")() is confined
    assert len(visits) == 1
    assert visits[0][-len(health.SERVICE_ROLES) - 1 :] == ("airflow", *health.SERVICE_ROLES)


def test_the_databases_a_role_reaches_are_the_ones_printed(tmp_path: Path) -> None:
    psql = tmp_path / "psql"
    psql.write_text('#!/bin/sh\n[ "$4" = "$2" ] || [ "$4" = open ]\n')
    psql.chmod(0o755)
    found = subprocess.run(
        ["sh", "-c", health.REACHED_DATABASES, "sh", "airflow", "airflow", "keycloak", "open"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
    )
    assert (found.returncode, found.stdout.split()) == (0, ["airflow", "open"])
