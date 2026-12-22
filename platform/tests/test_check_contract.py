"""The contract test: a contract in the words of Trino, asked of the engine that built it."""

from pathlib import Path
from types import ModuleType

import pytest
import yaml
from conftest import PLATFORM, load

from vend.product import Engine

ON_ENGINES = [engine.value for engine in Engine]
CONTRACTS = sorted((PLATFORM.parent / "products").glob("*/*/contract.odcs.yaml"))


@pytest.fixture
def check_contract(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return load("access/check_contract.py", monkeypatch)


def test_every_engine_has_a_way_to_its_tables(check_contract: ModuleType) -> None:
    assert set(check_contract.ENGINES) == set(ON_ENGINES)


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("varchar", ["TEXT", "varchar", "string", "text", "String"]),
        ("bigint", ["BIGINT", "bigint", "BIGINT", "BIGINT", "Int64"]),
        (
            "decimal(18,2)",
            [
                "DECIMAL(18, 2)",
                "decimal(18,2)",
                "DECIMAL(18, 2)",
                "DECIMAL(18, 2)",
                "Decimal(18, 2)",
            ],
        ),
        (
            "timestamp(6)",
            ["timestamp", "timestamp(6)", "timestamp", "timestamp", "DateTime"],
        ),
    ],
)
def test_a_type_is_said_as_the_engine_says_it(
    check_contract: ModuleType, declared: str, expected: list[str]
) -> None:
    engines = ["duckdb", "trino", "spark", "postgres", "clickhouse"]
    assert [check_contract.translated_type(declared, e) for e in engines] == expected


def test_a_rule_is_translated_and_on_trino_left_as_written(check_contract: ModuleType) -> None:
    rule = "SELECT date_diff('hour', max(_loaded_at), current_timestamp) FROM t"
    assert check_contract.translated_rule(rule, "trino") == rule
    for engine in set(ON_ENGINES) - {"trino"}:
        assert check_contract.translated_rule(rule, engine) != rule


@pytest.mark.parametrize("engine", ON_ENGINES)
@pytest.mark.parametrize("path", CONTRACTS, ids=lambda p: "__".join(p.parts[-3:-1]))
def test_every_contract_can_be_asked_of_every_engine(
    check_contract: ModuleType, path: Path, engine: str
) -> None:
    contract = check_contract.for_engine(yaml.safe_load(path.read_text()), engine, {"type": "x"})
    assert contract["servers"] == [{"server": "engine", "type": "x"}]


def test_a_rule_the_engine_cannot_be_asked_is_an_error(check_contract: ModuleType) -> None:
    with pytest.raises(Exception, match="(?i)support|parse|expect"):
        check_contract.translated_rule("SELECT approx_percentile(a, 0.5 FROM t", "postgres")


def test_spark_gets_a_name_for_the_outcome(check_contract: ModuleType) -> None:
    assert check_contract.translated_rule("SELECT max(a) FROM t", "spark").endswith(
        "MAX(a) AS outcome FROM t"
    )
