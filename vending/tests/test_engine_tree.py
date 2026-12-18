from pathlib import Path

import pytest
from typer.testing import CliRunner

from vend import engine_tree
from vend.cli import app
from vend.product import Engine
from vend.validate import engine_warnings, validate_product

ROOT = Path(__file__).parents[2]
NEW = ["new", "sales", "returns", "--base-url", "https://example.com/api", "--resource", "returns"]


@pytest.mark.parametrize(
    ("answers", "engine", "polars"),
    [
        ({}, Engine.DUCKDB, False),
        ({"other_domain": True, "postgres": True}, Engine.TRINO, False),
        ({"postgres": True, "spark": True}, Engine.POSTGRES, False),
        ({"spark": True}, Engine.SPARK, False),
        ({"large": True}, Engine.TRINO, False),
        ({"dataframe": True}, Engine.DUCKDB, True),
    ],
)
def test_the_first_yes_decides(answers: dict[str, bool], engine: Engine, polars: bool) -> None:
    advice = engine_tree.advise(answers)
    assert (advice.engine, advice.polars) == (engine, polars)


def test_the_path_stops_at_the_question_that_decided() -> None:
    advice = engine_tree.advise({"other_domain": False, "postgres": True, "spark": True})
    assert advice.answers == {"other_domain": False, "postgres": True}


def test_every_engine_can_come_out_and_has_strengths_and_limits() -> None:
    reachable = {question.engine for question in engine_tree.QUESTIONS} | {engine_tree.DEFAULT}
    assert reachable == set(Engine)
    for engine in Engine:
        profile = engine_tree.PROFILES[engine]
        assert profile.strengths and profile.limits


def test_the_explanation_names_strengths_and_the_engines_not_chosen() -> None:
    text = engine_tree.explain(engine_tree.advise({"postgres": True}))
    assert "advice: Postgres" in text
    assert engine_tree.PROFILES[Engine.POSTGRES].strengths[0] in text
    for other in (Engine.DUCKDB, Engine.TRINO, Engine.SPARK):
        assert f"  {engine_tree.PROFILES[other].title}: " in text


def test_the_readme_has_the_tree_as_it_is_written_here() -> None:
    readme = (ROOT / "README.md").read_text()
    start, end = "<!-- engine-tree:start -->\n", "\n<!-- engine-tree:end -->"
    shown = readme[readme.index(start) + len(start) : readme.index(end)]
    assert shown == engine_tree.markdown(), "update it with: uv run vend engine --markdown"


def test_new_records_the_answers_that_chose_the_engine(tmp_path: Path) -> None:
    answers = ["--answer", "other_domain=no", "--answer", "postgres=yes"]
    result = CliRunner().invoke(app, [*NEW, *answers, "--root", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "advice: Postgres" in result.output
    written = (tmp_path / "products" / "sales" / "returns" / "product.yml").read_text()
    assert "engine: postgres\nengine_choice:\n  other_domain: false\n  postgres: true\n" in written


def test_new_with_an_engine_asks_nothing_and_records_nothing(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, [*NEW, "--engine", "spark", "--root", str(tmp_path)])
    assert result.exit_code == 0, result.output
    written = (tmp_path / "products" / "sales" / "returns" / "product.yml").read_text()
    assert "engine: spark" in written
    assert "engine_choice" not in written


def test_new_without_an_engine_or_answers_stops_when_it_cannot_ask(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, [*NEW, "--root", str(tmp_path)])
    assert result.exit_code == 1
    assert "--answer other_domain=yes" in result.output


def test_validate_notes_an_engine_the_answers_do_not_lead_to(tmp_path: Path) -> None:
    CliRunner().invoke(app, [*NEW, "--answer", "other_domain=yes", "--root", str(tmp_path)])
    directory = tmp_path / "products" / "sales" / "returns"
    assert engine_warnings(directory) == []
    definition = directory / "product.yml"
    definition.write_text(definition.read_text().replace("engine: trino", "engine: spark"))
    assert engine_warnings(directory) == [
        "engine is spark; the answers in engine_choice lead to trino"
    ]
    definition.write_text(definition.read_text().replace("other_domain:", "nonsense:"))
    issues = validate_product(directory, tmp_path / "dbt", lint=False)
    assert any("engine_choice has no question named nonsense" in issue for issue in issues)
