from pathlib import Path

import pytest
from typer.testing import CliRunner

from vend import engine_tree
from vend.cli import app
from vend.product import Engine
from vend.validate import engine_warnings, validate_product

ROOT = Path(__file__).parents[2]
NEW = ["new", "sales", "returns", "--base-url", "https://example.com/api", "--resource", "returns"]


def answers(*keys: str) -> list[str]:
    return [part for key in keys for part in ("--answer", f"{key}=yes")]


def test_every_engine_has_as_many_strengths_as_the_others() -> None:
    counts = {len(profile.strengths) for profile in engine_tree.PROFILES.values()}
    assert set(engine_tree.PROFILES) == set(Engine)
    assert len(counts) == 1
    assert all(profile.limits for profile in engine_tree.PROFILES.values())


@pytest.mark.parametrize("engine", list(Engine))
def test_the_strengths_of_an_engine_lead_to_it(engine: Engine) -> None:
    said = {strength.key: True for strength in engine_tree.PROFILES[engine].strengths}
    advice = engine_tree.advise(said)
    assert advice.engines == (engine,)
    assert not advice.by_rule


def test_the_engine_with_the_most_strengths_wins() -> None:
    advice = engine_tree.advise({"one_machine": True, "large_joins": True, "consumers_sql": True})
    assert advice.engines == (Engine.TRINO,)
    assert [s.key for s in advice.matched[Engine.DUCKDB]] == ["one_machine"]


def test_a_tie_names_every_engine_that_fits() -> None:
    advice = engine_tree.advise({"one_machine": True, "in_postgres": True})
    assert advice.engines == (Engine.DUCKDB, Engine.POSTGRES)
    assert "no single advice: DuckDB and Postgres fit equally" in engine_tree.explain(advice)


def test_no_statement_that_holds_gives_no_advice() -> None:
    advice = engine_tree.advise({})
    assert advice.engines == ()
    assert "no advice" in engine_tree.explain(advice)


def test_reading_another_domain_is_a_rule_not_a_count() -> None:
    advice = engine_tree.advise({"other_domain": True, "in_postgres": True, "postgres_tools": True})
    assert advice.engines == (Engine.TRINO,)
    assert advice.by_rule


def test_the_catalog_text_names_what_an_engine_is_good_at_and_its_limits() -> None:
    for engine, profile in engine_tree.PROFILES.items():
        text = engine_tree.describe(engine)
        assert "**Good at**" in text and "**Limits on this platform**" in text
        assert f"**Stores as**\n\n{profile.stores}." in text
        assert profile.limits[0] in text


def test_the_readme_has_the_tree_as_it_is_written_here() -> None:
    readme = (ROOT / "README.md").read_text()
    start, end = "<!-- engine-tree:start -->\n", "\n<!-- engine-tree:end -->"
    shown = readme[readme.index(start) + len(start) : readme.index(end)]
    assert shown == engine_tree.markdown(), "update it with: uv run vend engine --markdown"


def test_new_records_the_answers_that_chose_the_engine(tmp_path: Path) -> None:
    said = answers("in_postgres", "postgres_tools")
    result = CliRunner().invoke(app, [*NEW, *said, "--root", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "advice: Postgres" in result.output
    written = (tmp_path / "products" / "sales" / "returns" / "product.yml").read_text()
    assert (
        "engine: postgres\nengine_choice:\n  in_postgres: true\n  postgres_tools: true\n" in written
    )


def test_new_with_an_engine_asks_nothing_and_records_nothing(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, [*NEW, "--engine", "spark", "--root", str(tmp_path)])
    assert result.exit_code == 0, result.output
    written = (tmp_path / "products" / "sales" / "returns" / "product.yml").read_text()
    assert "engine: spark" in written
    assert "engine_choice" not in written


def test_new_never_picks_an_engine_by_itself(tmp_path: Path) -> None:
    nothing = CliRunner().invoke(app, [*NEW, "--root", str(tmp_path)])
    assert nothing.exit_code == 1
    assert "give --engine" in nothing.output
    tie = CliRunner().invoke(
        app, [*NEW, *answers("one_machine", "spark_sql"), "--root", str(tmp_path)]
    )
    assert tie.exit_code == 1
    assert "choose one with --engine: duckdb, spark" in tie.output
    assert not (tmp_path / "products").exists()


def test_the_team_may_choose_against_the_advice_and_validate_notes_it(tmp_path: Path) -> None:
    said = [*answers("large_joins", "consumers_sql"), "--engine", "spark"]
    result = CliRunner().invoke(app, [*NEW, *said, "--root", str(tmp_path)])
    assert result.exit_code == 0, result.output
    directory = tmp_path / "products" / "sales" / "returns"
    assert engine_warnings(directory) == [
        "engine is spark; the answers in engine_choice call for trino"
    ]
    definition = directory / "product.yml"
    definition.write_text(definition.read_text().replace("large_joins:", "nonsense:"))
    issues = validate_product(directory, tmp_path / "dbt", lint=False)
    assert any("engine_choice has no question named nonsense" in issue for issue in issues)


def test_the_comparison_says_how_each_engine_stores_and_that_delta_is_not_offered() -> None:
    shown = engine_tree.compare()
    assert shown.count("stores as: Iceberg tables on Parquet files") == 3
    assert "stores as: Tables of Postgres itself" in shown
    assert "Delta Lake is not offered" in shown
