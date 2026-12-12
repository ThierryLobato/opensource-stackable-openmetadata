"""Verify that every service answers and that each dbt target reaches the catalog."""

import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DBT_TARGETS = ("duckdb", "trino", "spark")


def env_file() -> dict[str, str]:
    pairs = (
        line.split("=", 1)
        for line in (ROOT / ".env").read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    return dict(pairs)


def http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def compose_ok(service: str, *command: str) -> bool:
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", service, *command],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def dbt_check(target: str) -> Callable[[], bool]:
    return lambda: compose_ok(
        "airflow-scheduler",
        "dbt",
        "debug",
        "--target",
        target,
        "--project-dir",
        "/opt/platform/dbt",
    )


def main() -> int:
    env = env_file()
    checks: list[tuple[str, Callable[[], bool]]] = [
        (
            "airflow api",
            lambda: http_ok(f"http://localhost:{env['AIRFLOW_PORT']}/api/v2/monitor/health"),
        ),
        ("trino", lambda: http_ok(f"http://localhost:{env['TRINO_PORT']}/v1/info")),
        ("lakekeeper", lambda: http_ok(f"http://localhost:{env['LAKEKEEPER_PORT']}/health")),
        ("object storage", lambda: compose_ok("s3", "mc", "ready", "local")),
        (
            "trino reads catalog",
            lambda: compose_ok("trino", "trino", "--execute", "SHOW SCHEMAS FROM lake"),
        ),
        *((f"dbt target {target}", dbt_check(target)) for target in DBT_TARGETS),
    ]

    failed = False
    for name, check in checks:
        ok = check()
        print(f"{'ok  ' if ok else 'FAIL'}  {name}")
        failed |= not ok
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
