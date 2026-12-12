"""Verify that every service answers, that each dbt target reaches the catalog, and
that the least-privilege rules this stack already enforces still hold."""

import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DBT_TARGETS = ("duckdb", "trino", "spark")
SERVICE_ROLES = ("airflow", "lakekeeper")
# Secrets that Airflow and Trino have no business holding.
FOREIGN_SECRETS = (
    "POSTGRES_PASSWORD",
    "LAKEKEEPER_DB_PASSWORD",
    "LAKEKEEPER_ENCRYPTION_KEY",
    "OPENMETADATA_DB_PASSWORD",
    "S3_ROOT_PASSWORD",
    "S3_LAKEKEEPER_SECRET",
    "S3_INGESTION_SECRET",
    "S3_LANDING_READER_SECRET",
)
AIRFLOW_SERVICES = ("airflow-apiserver", "airflow-scheduler", "airflow-dag-processor")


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


def compose(
    service: str, *command: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    # Values travel through this process's environment, so no secret is on a command line.
    names = [flag for name in env or {} for flag in ("-e", name)]
    return subprocess.run(
        ["docker", "compose", "exec", "-T", *names, service, *command],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **(env or {})},
    )


def compose_ok(service: str, *command: str) -> bool:
    return compose(service, *command).returncode == 0


def roles_are_plain() -> bool:
    """No service role may be a superuser or create roles or databases."""
    names = ", ".join(f"'{role}'" for role in SERVICE_ROLES)
    query = (
        f"SELECT count(*) FROM pg_roles WHERE rolname IN ({names}) "
        "AND NOT (rolsuper OR rolcreaterole OR rolcreatedb)"
    )
    result = compose("postgres", "psql", "-U", "postgres", "-tAc", query)
    return result.stdout.strip() == str(len(SERVICE_ROLES))


def role_is_confined(role: str) -> Callable[[], bool]:
    """A service role reaches its own database and none of the others."""

    def check() -> bool:
        own = compose("postgres", "psql", "-U", role, "-d", role, "-tAc", "SELECT 1")
        others = [
            compose("postgres", "psql", "-U", role, "-d", other, "-tAc", "SELECT 1")
            for other in SERVICE_ROLES
            if other != role
        ]
        return own.returncode == 0 and all(other.returncode != 0 for other in others)

    return check


def storage_is_confined(env: dict[str, str]) -> Callable[[], bool]:
    """Each storage identity can do its own job and is refused outside it."""
    script = """
set -u
mc alias set w http://localhost:9000 ingestion "$WRITER" >/dev/null || exit 1
mc alias set r http://localhost:9000 landing-reader "$READER" >/dev/null || exit 1
mc alias set l http://localhost:9000 lakekeeper "$LAKE" >/dev/null || exit 1
mc ls "w/$LANDING_BUCKET" >/dev/null || exit 2
mc ls "r/$LANDING_BUCKET" >/dev/null || exit 3
mc ls "l/$LAKE_BUCKET" >/dev/null || exit 4
mc ls "w/$LAKE_BUCKET" >/dev/null 2>&1 && exit 5
mc ls "r/$LAKE_BUCKET" >/dev/null 2>&1 && exit 6
mc ls "l/$LANDING_BUCKET" >/dev/null 2>&1 && exit 7
echo probe | mc pipe "r/$LANDING_BUCKET/_health_probe" >/dev/null 2>&1 && exit 8
exit 0
"""
    variables = {
        "WRITER": env["S3_INGESTION_SECRET"],
        "READER": env["S3_LANDING_READER_SECRET"],
        "LAKE": env["S3_LAKEKEEPER_SECRET"],
        "LAKE_BUCKET": env["LAKE_BUCKET"],
        "LANDING_BUCKET": env["LANDING_BUCKET"],
    }
    return lambda: compose("s3", "sh", "-c", script, env=variables).returncode == 0


def holds_no_foreign_secret(service: str, env: dict[str, str]) -> Callable[[], bool]:
    """The service's environment contains none of the secrets that belong to others."""

    def check() -> bool:
        result = compose(service, "env")
        secrets = [env[name] for name in FOREIGN_SECRETS if env.get(name)]
        return result.returncode == 0 and not any(secret in result.stdout for secret in secrets)

    return check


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
        ("least privilege: service database roles have no admin rights", roles_are_plain),
        *(
            (f"least privilege: role {role} reaches only its own database", role_is_confined(role))
            for role in SERVICE_ROLES
        ),
        ("least privilege: storage identities are confined", storage_is_confined(env)),
        *(
            (
                f"least privilege: {service} holds no foreign secret",
                holds_no_foreign_secret(service, env),
            )
            for service in (*AIRFLOW_SERVICES, "trino")
        ),
    ]

    failed = False
    for name, check in checks:
        ok = check()
        print(f"{'ok  ' if ok else 'FAIL'}  {name}")
        failed |= not ok
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
