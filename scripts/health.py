"""Verify that every service answers, that each dbt target reaches the catalog, and
that the least-privilege rules this stack already enforces still hold."""

import base64
import functools
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from vend import idp, idp_admin, sync_status

ROOT = Path(__file__).resolve().parent.parent
DBT_TARGETS = ("duckdb", "trino", "spark", "postgres", "clickhouse")
# Example people: a consumer and an owner of sales, a consumer of finance, an administrator.
PEOPLE = ("anna", "erin", "carol", "dave")
SERVICE_ROLES = ("airflow", "lakekeeper", "keycloak", "openfga", "superset", "warehouse")
# Secrets that Airflow and Trino have no business holding.
FOREIGN_SECRETS = (
    "POSTGRES_PASSWORD",
    "LAKEKEEPER_DB_PASSWORD",
    "LAKEKEEPER_ENCRYPTION_KEY",
    "OPENMETADATA_DB_PASSWORD",
    "KEYCLOAK_DB_PASSWORD",
    "KEYCLOAK_ADMIN_PASSWORD",
    "OPENFGA_DB_PASSWORD",
    "OIDC_OPENFGA_SECRET",
    "OIDC_PLATFORM_ADMIN_SECRET",
    "OPA_ADMIN_TOKEN",
    "OIDC_OPENMETADATA_ADMIN_SECRET",
    "OIDC_DASHBOARD_SECRET",
    "OIDC_SUPERSET_SECRET",
    "SUPERSET_SECRET_KEY",
    "SUPERSET_DB_PASSWORD",
    "S3_ROOT_PASSWORD",
    "S3_LAKEKEEPER_SECRET",
    "S3_INGESTION_SECRET",
    "S3_LANDING_READER_SECRET",
    "S3_ARTIFACTS_SECRET",
    "S3_WAREHOUSE_SECRET",
    "WAREHOUSE_DB_PASSWORD",
    "WAREHOUSE_ROLE_KEY",
    "WAREHOUSE_CATALOG_PASSWORD",
    "CLICKHOUSE_ADMIN_PASSWORD",
    "CLICKHOUSE_ROLE_KEY",
    "CLICKHOUSE_CATALOG_PASSWORD",
)
# What Trino reads the landing zone, the warehouse and ClickHouse with is Trino's alone.
TRINO_SECRETS = ("S3_TRINO_SECRET", "WAREHOUSE_TRINO_PASSWORD", "CLICKHOUSE_TRINO_PASSWORD")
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
    except (urllib.error.URLError, OSError) as error:
        print(f"{url}: {error}")
        return False


def one_issuer(env: dict[str, str]) -> bool:
    """The identity provider names itself the same whatever name a request comes in under."""
    realm = f"http://localhost:{env.get('KEYCLOAK_PORT', '8082')}/realms/platform"
    names = []
    for host in (None, "keycloak:8080", "another.example"):
        request = urllib.request.Request(f"{realm}/.well-known/openid-configuration")
        if host:
            request.add_header("Host", host)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                names.append(json.load(response)["issuer"])
        except (urllib.error.URLError, OSError) as error:
            print(f"{realm} as {host}: {error}")
            return False
    if set(names) != {realm}:
        print(f"issuers {sorted(set(names))}, expected only {realm}")
    return set(names) == {realm}


def realm_is_current(env: dict[str, str]) -> bool:
    """The realm is imported once; one from an earlier release lacks what came after.

    Looked at without an administrator's right: the redirect addresses as a browser
    meets them, the memberships with the client that may only read groups.
    """
    url = f"http://localhost:{env.get('KEYCLOAK_PORT', '8082')}"
    wanted = json.loads((ROOT / "platform" / "keycloak" / "realm.json").read_text())
    try:
        behind = [
            f"{client} accepts an address realm.json does not name"
            for client in idp_admin.open_redirects(url, "platform", wanted, env)
        ]
        members = idp.group_members(
            url, "platform", "domain-reader", env["OIDC_DOMAIN_READER_SECRET"]
        )
    except (urllib.error.URLError, OSError) as error:
        print(f"{url}: {error}")
        return False
    behind += [
        f"{user['username']} is not in {group}"
        for user in wanted["users"]
        if user["username"].startswith(idp_admin.SERVICE_ACCOUNT)
        for group in (path.rsplit("/", 1)[-1] for path in user.get("groups", []))
        if user["username"] not in members.get(group, [])
    ]
    for line in behind:
        print(line)
    if behind:
        print("the realm is behind realm.json; run: uv run poe update-realm")
    return not behind


def airflow_healthy() -> bool:
    """Airflow answers 200 even when a part of it is down; the answer names each part."""
    url = "http://localhost:8080/api/v2/monitor/health"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            parts = json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as error:
        print(f"{url}: {error}")
        return False
    down = {
        name: part.get("status")
        for name, part in parts.items()
        if name in ("metadatabase", "scheduler", "dag_processor")
        and part.get("status") != "healthy"
    }
    if down:
        print(f"airflow: {down}")
    return not down


POLICY_AGE = """
import os, requests, time
headers = {"Authorization": f"Bearer {os.environ['OPA_ADMIN_TOKEN']}"}
data = requests.get(f"{os.environ['OPA_URL']}/v1/data/platform", headers=headers, timeout=10).json()
found = data.get("result", {})
age = (time.time_ns() - found.get("synced_at_ns", 0)) / 1e9
print(f"policy data is {age:.0f}s old, valid for {found.get('valid_ns', 0) / 1e9:.0f}s")
raise SystemExit(0 if age < found.get("valid_ns", 0) / 1e9 / 2 else 1)
"""


def policy_data_is_fresh() -> bool:
    """The access sync wrote the policy engine's data within half the time it stays valid."""
    result = compose("access-watch", "python", "-c", POLICY_AGE)
    if result.returncode != 0:
        print((result.stdout.strip() or result.stderr.strip())[-300:])
    return result.returncode == 0


SYNC_RECORDS = """
import json, os, requests
headers = {"Authorization": f"Bearer {os.environ['OPA_ADMIN_TOKEN']}"}
url = f"{os.environ['OPA_URL']}/v1/data/access_sync"
print(json.dumps(requests.get(url, headers=headers, timeout=10).json().get("result", {})))
"""


def last_sync_round_succeeded() -> bool:
    """The policy data is written first in a round, so its age hides a round that failed."""
    result = compose("access-watch", "python", "-c", SYNC_RECORDS)
    if result.returncode != 0:
        print(result.stderr.strip()[-300:])
        return False
    kept = json.loads(result.stdout.strip().splitlines()[-1])
    wrong = sync_status.verdict(kept.get(sync_status.LAST_ROUND.replace("-", "_")), time.time_ns())
    if wrong:
        good = kept.get(sync_status.LAST_SUCCESS.replace("-", "_"))
        since = (
            f"{(time.time_ns() - good['finished_ns']) / 1e9:.0f}s ago" if good else "not recorded"
        )
        print(f"{wrong}; the last round without failures: {since}")
    return not wrong


def compose(
    service: str, *command: str, env: dict[str, str] | None = None, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    # Values travel through this process's environment, so no secret is on a command line.
    names = [flag for name in env or {} for flag in ("-e", name)]
    return subprocess.run(
        ["docker", "compose", "exec", "-T", *names, service, *command],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        input=stdin,
        env={**os.environ, **(env or {})},
    )


def compose_ok(service: str, *command: str) -> bool:
    return compose(service, *command).returncode == 0


def roles_are_plain() -> bool:
    """No service role is a superuser or creates databases; only the warehouse creates roles.

    The owner of the warehouse gives every domain its role. Postgres lets it manage only the
    roles it created itself, and the roles in the warehouse cannot create anything further.
    """
    names = ", ".join(f"'{role}'" for role in SERVICE_ROLES)
    query = (
        f"SELECT count(*) FROM pg_roles WHERE rolname IN ({names}) "
        "AND NOT (rolsuper OR rolcreatedb) AND rolcreaterole = (rolname = 'warehouse')"
    )
    plain = compose("postgres", "psql", "-U", "postgres", "-tAc", query)
    inside = (
        "SELECT count(*) FROM pg_roles WHERE (rolname ~ '^(domain|test)_' OR rolname IN "
        "('landing_loader', 'trino_reader', 'catalog_reader')) "
        "AND (rolsuper OR rolcreaterole OR rolcreatedb)"
    )
    elevated = compose("postgres", "psql", "-U", "postgres", "-tAc", inside)
    return plain.stdout.strip() == str(len(SERVICE_ROLES)) and elevated.stdout.strip() == "0"


# Prints each database the role given first gets into.
REACHED_DATABASES = """
role=$1
shift
for database in "$@"; do
    psql -U "$role" -d "$database" -tAc 'SELECT 1' >/dev/null 2>&1 && echo "$database"
done
exit 0
"""


def role_is_confined(role: str) -> Callable[[], bool]:
    """A service role reaches its own database and none of the others."""

    def check() -> bool:
        reached = compose("postgres", "sh", "-c", REACHED_DATABASES, "sh", role, *SERVICE_ROLES)
        return reached.returncode == 0 and reached.stdout.split() == [role]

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
        # People are logged in by the API server alone.
        login = () if service == "airflow-apiserver" else ("OIDC_AIRFLOW_SECRET",)
        trino = () if service == "trino" else TRINO_SECRETS
        foreign = (*FOREIGN_SECRETS, *login, *trino)
        secrets = [env[name] for name in foreign if env.get(name)]
        return result.returncode == 0 and not any(secret in result.stdout for secret in secrets)

    return check


# dbt reaches the catalog, the warehouse and ClickHouse as a domain, so the check borrows the first
# domain identity Airflow holds for each. It stays inside the container; all that is printed
# is which of the targets given answered.
DBT_AS_DOMAIN = """
import json, os, subprocess, sys

def connections(*arguments):
    command = ["airflow", "connections", *arguments, "-o", "json"]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)

names = [c["conn_id"] for c in connections("list")]

def first(prefix):
    return connections("get", next(name for name in names if name.startswith(prefix)))[0]

identity = first("domain_")
os.environ.update(LAKE_CLIENT_ID=identity["login"], LAKE_CLIENT_SECRET=identity["password"])
for store in ("warehouse", "clickhouse"):
    role = first(f"{store}_")
    for part, field in (("HOST", "host"), ("USER", "login"), ("PASSWORD", "password")):
        os.environ[f"{store.upper()}_{part}"] = role[field]
token = subprocess.run(
    ["python", "/opt/platform/access/access_token.py"], capture_output=True, text=True, check=True
)
os.environ["TRINO_TOKEN"] = token.stdout.strip()
reached = {}
for target in sys.argv[1:]:
    debug = ["dbt", "debug", "--target", target, "--project-dir", "/opt/platform/dbt"]
    reached[target] = subprocess.run(debug, capture_output=True, check=False).returncode == 0
print(json.dumps(reached))
"""


def dbt_checks() -> list[tuple[str, Callable[[], bool]]]:
    """A check per dbt target. The identities are the same for all, so they are fetched once."""

    @functools.cache
    def reached() -> dict[str, bool]:
        result = compose("airflow-scheduler", "python", "-c", DBT_AS_DOMAIN, *DBT_TARGETS)
        lines = result.stdout.strip().splitlines()
        try:
            found = json.loads(lines[-1]) if result.returncode == 0 and lines else {}
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}

    def check(target: str) -> Callable[[], bool]:
        return lambda: reached().get(target, False)

    return [(f"dbt target {target}", check(target)) for target in DBT_TARGETS]


def probe(
    name: str,
    python: str = "python",
    env: dict[str, str] | None = None,
    service: str = "airflow-scheduler",
) -> bool:
    """Run a script from scripts/probes inside a service and show what it reports."""
    script = (ROOT / "scripts" / "probes" / name).read_text()
    result = compose(service, python, "-", stdin=script, env=env)
    # A probe that broke off says why on the other channel, whatever it printed before.
    why = result.stderr.strip()[-800:] if result.returncode else ""
    report = "\n".join(filter(None, [result.stdout.strip(), why]))
    if report:
        print(report)
    return result.returncode == 0


def airflow_follows_domains(env: dict[str, str]) -> bool:
    """Log in as the example people; each must see the DAGs of the own domain only."""
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "probes" / "airflow_login.py"), *PEOPLE],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "DEMO_USER_PASSWORD": env["DEMO_USER_PASSWORD"],
            "AIRFLOW_URL": "http://localhost:8080",
        },
    )
    if result.returncode != 0:
        print(result.stderr.strip()[-300:])
        return False
    seen = {line["user"]: line["dags"] for line in map(json.loads, result.stdout.splitlines())}
    sales = [dag for dag in seen["dave"] if dag.startswith("sales__")]
    finance = [dag for dag in seen["dave"] if dag.startswith("finance__")]
    return (
        bool(sales)
        and seen["anna"] == sales
        and seen["erin"] == sales
        and seen["carol"] == finance
        and len(seen["dave"]) >= len(sales) + len(finance)
    )


def as_a_browser(env: dict[str, str], script: str, *people: str) -> subprocess.CompletedProcess:
    """Run a probe that logs in the way a browser on this machine does."""
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "probes" / script), *people],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "DEMO_USER_PASSWORD": env["DEMO_USER_PASSWORD"],
            "OPENMETADATA_URL": "http://localhost:8585",
            "OIDC_BROWSER_REALM_URL": (
                f"http://localhost:{env.get('KEYCLOAK_PORT', '8082')}/realms/platform"
            ),
        },
    )


def nobody_picks_their_own_name(env: dict[str, str]) -> bool:
    """A person cannot change the address OpenMetadata may know them by."""
    result = as_a_browser(env, "openmetadata_takeover.py", "anna")
    if result.returncode != 0:
        print((result.stdout.strip() or result.stderr.strip())[-300:])
    return result.returncode == 0


def catalog_login_follows_idp(env: dict[str, str]) -> bool:
    """Log in to OpenMetadata as the example people; only the administrator may manage."""
    result = as_a_browser(env, "openmetadata_login.py", "dave", "anna")
    if result.returncode != 0:
        print(result.stderr.strip()[-300:])
        return False
    seen = {line["user"]: line for line in map(json.loads, result.stdout.splitlines())}
    return (
        seen[None]["status"] == 401
        and seen["dave"]["status"] == 200
        and seen["dave"]["admin"]
        and seen["anna"]["status"] == 200
        and not seen["anna"]["admin"]
    )


def catalog_signs_with_its_own_key(env: dict[str, str]) -> bool:
    """The key OpenMetadata says it signs with is the one in .env, not the public one."""
    url = "http://localhost:8585/api/v1/system/config/jwks"
    public = base64.b64decode(env.get("OPENMETADATA_SIGNING_KEY", "").rpartition(".")[2])
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            keys = json.load(response)["keys"]
    except (urllib.error.URLError, OSError, ValueError) as error:
        print(f"{url}: {error}")
        return False
    return bool(keys) and all(base64.urlsafe_b64decode(k["n"] + "==") in public for k in keys)


def main() -> int:
    env = env_file()
    checks: list[tuple[str, Callable[[], bool]]] = [
        (
            "airflow api",
            airflow_healthy,
        ),
        (
            "dashboard",
            lambda: http_ok("http://localhost:8501/_stcore/health"),
        ),
        ("trino", lambda: compose_ok("trino", "curl", "-sf", "http://localhost:8080/v1/info")),
        (
            "clickhouse",
            lambda: compose_ok("clickhouse", "wget", "-qO-", "http://127.0.0.1:8123/ping"),
        ),
        ("identity provider: one issuer under every name", lambda: one_issuer(env)),
        ("identity provider: the realm is as realm.json has it", lambda: realm_is_current(env)),
        ("lakekeeper", lambda: http_ok(f"http://localhost:{env['LAKEKEEPER_PORT']}/health")),
        ("object storage", lambda: compose_ok("s3", "mc", "ready", "local")),
        *dbt_checks(),
        (
            "least privilege: people see only the DAGs of their domain",
            lambda: airflow_follows_domains(env),
        ),
        (
            "least privilege: the catalog keeps domains apart",
            lambda: probe("catalog_isolation.py"),
        ),
        (
            "least privilege: trino enforces domains and masks classified columns",
            lambda: probe(
                "trino_access.py",
                python="/opt/platform-venv/bin/python",
                env={"DEMO_USER_PASSWORD": env["DEMO_USER_PASSWORD"]},
            ),
        ),
        ("access sync: the policy engine's data is recent", policy_data_is_fresh),
        ("access sync: the last round finished without failures", last_sync_round_succeeded),
        (
            "least privilege: a domain's landing zone keys stop at that domain",
            lambda: probe("landing_access.py"),
        ),
        (
            "least privilege: a domain's user in ClickHouse stops at that domain",
            lambda: probe("clickhouse_access.py"),
        ),
        (
            "least privilege: a domain's role in Postgres makes tables and nothing else",
            lambda: probe("warehouse_access.py"),
        ),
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
    if "catalog" in env.get("COMPOSE_PROFILES", ""):
        checks.append(
            (
                "least privilege: openmetadata signs with a key of its own",
                lambda: catalog_signs_with_its_own_key(env),
            )
        )
        checks.append(
            (
                "least privilege: openmetadata logs people in through the identity provider",
                lambda: catalog_login_follows_idp(env),
            )
        )
        checks.append(
            (
                "least privilege: nobody becomes someone else in openmetadata",
                lambda: nobody_picks_their_own_name(env),
            )
        )

    if "bi" in env.get("COMPOSE_PROFILES", ""):
        checks.append(("superset", lambda: http_ok("http://localhost:8088/health")))
        checks.append(
            (
                "least privilege: superset asks trino as the person looking",
                lambda: probe(
                    "superset_access.py",
                    env={"DEMO_USER_PASSWORD": env["DEMO_USER_PASSWORD"]},
                    service="superset",
                ),
            )
        )

    failed = False
    for name, check in checks:
        ok = check()
        print(f"{'ok  ' if ok else 'FAIL'}  {name}")
        failed |= not ok
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
