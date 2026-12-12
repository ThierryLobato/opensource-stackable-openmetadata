"""Prepare OpenMetadata for the platform and hand Airflow one narrow token.

Runs once per start of the catalog profile, as the OpenMetadata admin:
1. replaces the admin's well-known default password with the generated one from .env;
2. creates a bot that may only maintain the entities the catalog sync writes;
3. stores that bot's token as an encrypted Airflow connection.

The admin password never reaches the Airflow services.
"""

import base64
import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API = os.environ["OPENMETADATA_URL"].rstrip("/") + "/api/v1"
CONNECTION = "openmetadata"
BOT = "platform-sync"
DEFAULT_PASSWORD = "admin"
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
]
SYNC_OPERATIONS = ["Create", "EditAll", "ViewAll", "BulkCreate", "BulkUpdate"]
# The ingestion removes what no longer exists in the lake, so it may delete these and only these.
REMOVABLE_RESOURCES = ["database", "databaseSchema", "table", "storedProcedure"]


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
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        # Some endpoints, such as the password change, answer with plain text.
        return {}


def login(email: str, password: str) -> str | None:
    encoded = base64.b64encode(password.encode()).decode()
    try:
        return call("/users/login", body={"email": email, "password": encoded})["accessToken"]
    except RuntimeError:
        return None


def admin_token() -> str:
    email = os.environ["OPENMETADATA_ADMIN_EMAIL"]
    password = os.environ["OPENMETADATA_ADMIN_PASSWORD"]
    token = login(email, password)
    if token:
        return token
    token = login(email, DEFAULT_PASSWORD)
    if not token:
        raise RuntimeError("cannot sign in to OpenMetadata with the password from .env")
    call(
        "/users/changePassword",
        token,
        {
            "username": email.split("@")[0],
            "oldPassword": DEFAULT_PASSWORD,
            "newPassword": password,
            "confirmPassword": password,
            "requestType": "SELF",
        },
        method="PUT",
    )
    print("Replaced the default admin password with the one from .env.")
    return login(email, password) or token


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
    return call(f"/users/auth-mechanism/{user['id']}", admin)["config"]["JWTToken"]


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


if __name__ == "__main__":
    store(sync_bot_token(admin_token()))
    print(f"Stored the {BOT} token as Airflow connection '{CONNECTION}'.")
