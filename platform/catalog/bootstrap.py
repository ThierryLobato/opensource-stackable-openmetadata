"""Prepare OpenMetadata for the platform and hand Airflow one narrow token.

Runs once per start of the catalog profile. It signs in with its own client at the
identity provider, which OpenMetadata accepts as an administrator, and then:
1. creates a bot that may only maintain the entities the catalog sync writes;
2. stores that bot's token as an encrypted Airflow connection.

OpenMetadata has no local accounts: people log in through the identity provider too.
The bootstrap's secret never reaches the Airflow services.
"""

import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API = os.environ["OPENMETADATA_URL"].rstrip("/") + "/api/v1"
CONNECTION = "openmetadata"
BOT = "platform-sync"
ADMIN_CLIENT = "openmetadata-admin"
TOKEN_DAYS = "30"
# What sync.py creates and updates. Nothing on users, roles, policies or bots.
SYNC_RESOURCES = [
    "databaseService",
    "database",
    "databaseSchema",
    "table",
    "storedProcedure",
    "query",
    "classification",
    "tag",
    "testDefinition",
    "testSuite",
    "testCase",
    "testCaseResult",
    "team",
    "domain",
    "dataProduct",
    "dataContract",
    "pipelineService",
    "pipeline",
    "storageService",
    "container",
    "dashboardService",
    "dashboard",
    "metric",
]
SYNC_OPERATIONS = ["Create", "EditAll", "ViewAll", "BulkCreate", "BulkUpdate"]
# The ingestion removes what no longer exists in the lake, and the sync a metric that no
# model defines any more, so it may delete these and only these.
FORMER_SERVICES = ("lake", "warehouse")
REMOVABLE_RESOURCES = ["database", "databaseSchema", "table", "storedProcedure", "metric"]


def call(
    path: str, token: str | None = None, body: object = None, method: str | None = None
) -> Any:  # noqa: ANN401
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{API}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            content = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise RuntimeError(f"{method or 'GET'} {path}: {error.code} {detail}") from error
    return json.loads(content) if content else {}


def admin_token() -> str:
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": ADMIN_CLIENT,
            "client_secret": os.environ["OIDC_OPENMETADATA_ADMIN_SECRET"],
        }
    ).encode()
    request = urllib.request.Request(os.environ["LAKE_TOKEN_URI"], data=form)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["access_token"]


def sync_bot_token(admin: str) -> str:
    policy = call(
        "/policies",
        admin,
        {
            "name": "PlatformSyncPolicy",
            "description": "Lets the catalog sync maintain the entities it writes.",
            "rules": [
                {
                    "name": "maintain-synced-entities",
                    "effect": "allow",
                    "operations": SYNC_OPERATIONS,
                    "resources": SYNC_RESOURCES,
                },
                {
                    "name": "remove-what-left-the-lake",
                    "effect": "allow",
                    "operations": ["Delete"],
                    "resources": REMOVABLE_RESOURCES,
                },
            ],
        },
        method="PUT",
    )
    call(
        "/roles",
        admin,
        {"name": "PlatformSyncRole", "policies": [policy["fullyQualifiedName"]]},
        method="PUT",
    )
    role = call("/roles/name/PlatformSyncRole", admin)
    user = call(
        "/users",
        admin,
        {
            "name": BOT,
            "email": f"{BOT}@openmetadata.local",
            "isBot": True,
            "botName": BOT,
            "roles": [role["id"]],
            "authenticationMechanism": {
                "authType": "JWT",
                "config": {"JWTTokenExpiry": TOKEN_DAYS},
            },
        },
        method="PUT",
    )
    call("/bots", admin, {"name": BOT, "botUser": BOT}, method="PUT")
    # A new token every time: the one the bot has may be near its end, or signed with a key
    # that is no longer used.
    return call(
        f"/users/generateToken/{user['id']}", admin, {"JWTTokenExpiry": TOKEN_DAYS}, method="PUT"
    )["JWTToken"]


def store(token: str) -> None:
    connection = {"conn_type": "http", "host": os.environ["OPENMETADATA_URL"], "password": token}
    # Imported from a private file so the token never shows up in a process listing.
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "connection.json"
        file.touch(mode=0o600)
        file.write_text(json.dumps({CONNECTION: connection}))
        subprocess.run(
            ["airflow", "connections", "import", str(file), "--overwrite"],
            check=True,
            capture_output=True,
        )


def remove_former_services(admin: str) -> None:
    """A service was a store before it was an engine; the sync moved the tables."""
    for former in FORMER_SERVICES:
        try:
            call(
                f"/services/databaseServices/name/{former}?hardDelete=true&recursive=true",
                admin,
                method="DELETE",
            )
        except RuntimeError as error:
            if " 404 " not in str(error):
                raise
        else:
            print(f"Removed the former database service '{former}'.")


if __name__ == "__main__":
    admin = admin_token()
    store(sync_bot_token(admin))
    remove_former_services(admin)
    print(f"Stored the {BOT} token as Airflow connection '{CONNECTION}'.")
