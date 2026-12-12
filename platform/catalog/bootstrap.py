"""Hand Airflow the ingestion bot's token, and nothing more.

Runs once per start of the catalog profile. It signs in as the OpenMetadata admin only
to read the bot token, then stores that token as an encrypted Airflow connection. The
admin password never reaches the Airflow services.
"""

import base64
import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

API = os.environ["OPENMETADATA_URL"].rstrip("/") + "/api/v1"
CONNECTION = "openmetadata"
BOT = "ingestion-bot"


def call(path: str, token: str | None = None, body: dict | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{API}{path}", data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def bot_token() -> str:
    password = base64.b64encode(os.environ["OPENMETADATA_ADMIN_PASSWORD"].encode()).decode()
    login = call(
        "/users/login",
        body={"email": os.environ["OPENMETADATA_ADMIN_EMAIL"], "password": password},
    )
    admin = login["accessToken"]
    bot_user = call(f"/bots/name/{BOT}", admin)["botUser"]["id"]
    return call(f"/users/auth-mechanism/{bot_user}", admin)["config"]["JWTToken"]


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
    store(bot_token())
    print(f"Stored the {BOT} token as Airflow connection '{CONNECTION}'.")
