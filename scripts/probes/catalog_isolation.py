"""Runs inside an Airflow container: prove that the catalog keeps domains apart.

Every domain identity must reach its own gold namespace. Of another domain it is refused
bronze and silver, it creates nothing, and in gold it sees at most tables a contract offers:
those are given one at a time. Without a token nothing is served.
Exits non-zero, naming what went wrong, as soon as one expectation fails.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import requests

from vend import policy

CATALOG = f"{os.environ['LAKE_CATALOG_URI']}/v1"
WAREHOUSE = os.environ["LAKE_WAREHOUSE"]
PRODUCTS = Path(os.environ.get("PLATFORM_DIR", "/opt/platform")) / "products"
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

    offered = {(table.schema, table.table) for table in policy.gold_tables(PRODUCTS)}
    failures: list[str] = []
    for domain, identity in domains.items():
        as_domain = session(identity["login"], identity["password"])
        config = as_domain.get(f"{CATALOG}/config", params={"warehouse": WAREHOUSE}, timeout=30)
        config.raise_for_status()
        settings = config.json()
        prefix = {**settings.get("defaults", {}), **settings.get("overrides", {})}["prefix"]
        for other in domains:
            for layer in ("bronze", "silver", "gold"):
                schema = f"{other}__{layer}"
                tables = f"{CATALOG}/{prefix}/namespaces/{schema}/tables"
                listed = as_domain.get(tables, timeout=30)
                if other == domain:
                    if listed.status_code != 200:
                        failures.append(f"{domain} cannot list {schema} ({listed.status_code})")
                    continue
                if listed.status_code not in REFUSED:
                    seen = {(schema, one["name"]) for one in listed.json()["identifiers"]}
                    if layer != "gold" or seen - offered:
                        failures.append(f"{domain} sees in {schema}: {sorted(seen - offered)}")
                created = as_domain.post(tables, json=PROBE_TABLE, timeout=30).status_code
                if created not in REFUSED:
                    failures.append(f"{domain} can create a table in {schema} ({created})")
                    as_domain.delete(f"{tables}/{PROBE_TABLE['name']}", timeout=30)

    print("\n".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
