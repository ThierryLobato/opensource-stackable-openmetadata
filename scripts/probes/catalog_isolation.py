"""Runs inside an Airflow container: prove that the catalog keeps domains apart.

Every domain identity must reach its own gold namespace, and be refused when it
lists or creates tables in another domain's. Without a token nothing is served.
Exits non-zero, naming what went wrong, as soon as one expectation fails.
"""

import json
import os
import subprocess
import sys

import requests

CATALOG = f"{os.environ['LAKE_CATALOG_URI']}/v1"
WAREHOUSE = os.environ["LAKE_WAREHOUSE"]
REFUSED = (401, 403, 404)
PROBE_TABLE = {
    "name": "access_probe",
    "schema": {
        "type": "struct",
        "schema-id": 0,
        "fields": [{"id": 1, "name": "id", "required": False, "type": "int"}],
    },
}


def connections(*arguments: str) -> list[dict[str, str]]:
    command = ["airflow", "connections", *arguments, "-o", "json"]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


def session(client_id: str, secret: str) -> requests.Session:
    response = requests.post(
        os.environ["LAKE_TOKEN_URI"],
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": secret,
            "scope": "lakekeeper",
        },
        timeout=30,
    )
    response.raise_for_status()
    authorized = requests.Session()
    authorized.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    return authorized


def main() -> int:
    anonymous = requests.get(f"{CATALOG}/config", params={"warehouse": WAREHOUSE}, timeout=30)
    if anonymous.status_code != 401:
        print(f"a request without a token got {anonymous.status_code}, expected 401")
        return 1

    names = [c["conn_id"] for c in connections("list") if c["conn_id"].startswith("domain_")]
    domains = {name.removeprefix("domain_"): connections("get", name)[0] for name in names}
    if len(domains) < 2:
        print("needs two domains to compare")
        return 1

    failures: list[str] = []
    for domain, identity in domains.items():
        as_domain = session(identity["login"], identity["password"])
        config = as_domain.get(f"{CATALOG}/config", params={"warehouse": WAREHOUSE}, timeout=30)
        config.raise_for_status()
        settings = config.json()
        prefix = {**settings.get("defaults", {}), **settings.get("overrides", {})}["prefix"]
        for other in domains:
            tables = f"{CATALOG}/{prefix}/namespaces/{other}__gold/tables"
            listed = as_domain.get(tables, timeout=30).status_code
            if other == domain:
                if listed != 200:
                    failures.append(f"{domain} cannot list its own gold namespace ({listed})")
                continue
            if listed not in REFUSED:
                failures.append(f"{domain} can list tables of {other} ({listed})")
            created = as_domain.post(tables, json=PROBE_TABLE, timeout=30).status_code
            if created not in REFUSED:
                failures.append(f"{domain} can create a table in {other} ({created})")
                as_domain.delete(f"{tables}/{PROBE_TABLE['name']}", timeout=30)

    print("\n".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
