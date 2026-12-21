"""The catalog sync runs with the settings it names and nothing else of the worker."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAG = ROOT / "platform" / "airflow" / "dags" / "catalog_sync.py"
SYNC = ROOT / "platform" / "catalog" / "sync.py"
READ = re.compile(r"""os\.environ(?:\.get\(|\[)\s*f?["']([A-Z_]+)["']""")


def handed_over() -> set[str]:
    tree = ast.parse(DAG.read_text())
    inherited = next(
        ast.literal_eval(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and node.targets[0].id == "INHERITED"
    )
    own = {
        key.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Constant) and str(key.value).isupper()
    }
    return set(inherited) | own


def test_the_task_does_not_take_the_workers_environment() -> None:
    assert "append_env=False" in DAG.read_text()
    assert "append_env=True" not in DAG.read_text()


def test_every_setting_the_sync_reads_is_handed_to_it() -> None:
    read = set(READ.findall(SYNC.read_text()))
    assert read, "the sync reads its settings from the environment"
    assert read <= handed_over(), read - handed_over()
