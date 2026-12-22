from itertools import product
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
    assert all(engine_tree.limits_of(engine) for engine in Engine)


@pytest.mark.parametrize("engine", list(Engine))
def test_the_strengths_of_an_engine_lead_to_it(engine: Engine) -> None:
    said = {strength.key: True for strength in engine_tree.PROFILES[engine].strengths}
    assert engine_tree.advise(said).engine is engine


def test_every_set_of_answers_ends_in_an_engine_that_can_do_it() -> None:
    for values in product([False, True], repeat=len(engine_tree.KEYS)):
        advice = engine_tree.advise(dict(zip(engine_tree.KEYS, values, strict=True)))
        left = [engine for engine, limits in advice.ruled_out.items() if not limits]
        if advice.engine:
            assert advice.engine in left
        else:
            assert not left or not any(advice.matched[engine] for engine in left)


def test_where_two_engines_fit_the_higher_step_decides() -> None:
    advice = engine_tree.advise({"runs_often": True, "on_a_laptop": True, "in_postgres": True})
    assert advice.engine is Engine.POSTGRES
    assert [s.key for s in advice.matched[Engine.DUCKDB]] == ["runs_often", "on_a_laptop"]


def test_the_questions_stop_where_the_tree_ends() -> None:
    said = {limit.key: False for limit in engine_tree.LIMITS}
    asked = []
    while question := engine_tree.next_question(said):
        asked.append(question.key)
        said[question.key] = question.key == "spark_code"
    assert asked == [
        "in_postgres",
        "postgres_tools",
        "aggregates_many_rows",
        "events_over_time",
        "spark_code",
    ]


def test_no_statement_that_holds_gives_no_advice() -> None:
    advice = engine_tree.advise({})
    assert advice.engine is None
    assert "no advice" in engine_tree.explain(advice)


def test_a_limit_rules_an_engine_out_whatever_its_strengths() -> None:
    advice = engine_tree.advise({"always_readable": True, "runs_often": True, "on_a_laptop": True})
    assert advice.engine is Engine.SPARK
    assert [limit.key for limit in advice.ruled_out[Engine.DUCKDB]] == ["always_readable"]
    assert "DuckDB: ruled out" in engine_tree.explain(advice)


def test_no_engine_is_prescribed_for_reading_other_products() -> None:
    lake = engine_tree.advise({"reads_lake": True})
    assert [e for e, limits in lake.ruled_out.items() if limits] == [
        Engine.POSTGRES,
        Engine.CLICKHOUSE,
    ]
    warehouse = engine_tree.advise({"reads_warehouse": True})
    assert warehouse.engine is Engine.POSTGRES
    assert engine_tree.advise({"reads_clickhouse": True}).engine is Engine.CLICKHOUSE
    partly = engine_tree.advise({"other_domain_partly": True})
    assert partly.engine is Engine.TRINO


def test_questions_of_an_engine_that_is_ruled_out_are_not_asked() -> None:
    said = {limit.key: limit.key == "in_the_lake" for limit in engine_tree.LIMITS}
    asked = []
    while question := engine_tree.next_question(said):
        asked.append(question.key)
        said[question.key] = False
    assert "in_postgres" not in asked and "runs_often" in asked


def test_the_catalog_text_names_what_an_engine_is_good_at_and_its_limits() -> None:
    for engine, profile in engine_tree.PROFILES.items():
        text = engine_tree.describe(engine)
        assert "**Good at**" in text and "**Limits on this platform**" in text
        assert f"**Stores as**\n\n{profile.stores}." in text
        assert f"**Reads of another domain**\n\n{profile.reads_other_domain}." in text
        assert engine_tree.limits_of(engine)[0].when in text


def test_the_readme_has_the_tree_as_it_is_written_here() -> None:
    readme = (ROOT / "README.md").read_text()
    written = {"engine-diagram": engine_tree.diagram(), "engine-tree": engine_tree.markdown()}
    for name, text in written.items():
        start, end = f"<!-- {name}:start -->\n", f"\n<!-- {name}:end -->"
        shown = readme[readme.index(start) + len(start) : readme.index(end)]
        assert shown == text, "update it with: uv run vend engine --markdown"


def test_the_diagram_has_every_step_and_ends_in_each_engine() -> None:
    shown = engine_tree.diagram()
    assert all(step.question in shown and step.why in shown for step in engine_tree.TREE)
    assert {step.engine for step in engine_tree.TREE} == set(Engine)
    asked = {key for step in engine_tree.TREE for key in (*step.keys, *step.unless)}
    assert asked == set(engine_tree.KEYS)


def test_for_and_against_names_every_strength_and_every_limit_of_an_engine() -> None:
    rows = engine_tree.for_and_against()[2:]
    for row, (engine, profile) in zip(rows, engine_tree.PROFILES.items(), strict=True):
        good, bad = row.split(" | ")[1:]
        assert good.count("+ ") == len(profile.strengths)
        assert all(limit.when in bad for limit in engine_tree.limits_of(engine))
        assert all(text in bad for text in profile.always)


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
    small = CliRunner().invoke(app, [*NEW, "--answer", "in_the_lake=yes", "--root", str(tmp_path)])
    assert small.exit_code == 1
    assert "choose one with --engine: duckdb, trino, spark, postgres, clickhouse" in small.output
    assert not (tmp_path / "products").exists()


def test_the_team_may_choose_against_the_advice_and_validate_notes_it(tmp_path: Path) -> None:
    said = [*answers("large_joins", "scale_out"), "--engine", "spark"]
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
    assert "stores as: Tables of ClickHouse itself" in shown
    assert "Delta Lake is not offered" in shown


@pytest.mark.parametrize("engine", list(Engine))
def test_the_limits_on_reading_a_store_are_the_rule_validate_applies(engine: Engine) -> None:
    # `vend validate` refuses a ref() to a table outside the reader's own store.
    for store in {engine.catalog for engine in Engine}:
        limit = next(limit for limit in engine_tree.LIMITS if limit.key == f"reads_{store}")
        assert (engine in limit.rules_out) == (engine.catalog != store)


def test_every_strength_and_limit_is_a_statement_and_a_question() -> None:
    for item in engine_tree.QUESTIONS:
        assert item.question.endswith("?") and not item.when.endswith((".", "?"))
    keys = [item.key for item in engine_tree.QUESTIONS]
    assert len(keys) == len(set(keys))
