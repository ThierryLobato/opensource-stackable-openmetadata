"""Store the storage identities as encrypted Airflow connections.

The DAG factory hands each of them to the one task that needs it, so the keys are
not in the environment of the Airflow services.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

CONNECTIONS = {
    "landing_writer": ("ingestion", "S3_INGESTION_SECRET"),
    "landing_reader": ("landing-reader", "S3_LANDING_READER_SECRET"),
}


def main() -> None:
    connections = {
        name: {"conn_type": "generic", "login": key, "password": os.environ[variable]}
        for name, (key, variable) in CONNECTIONS.items()
    }
    # Imported from a private file so no secret shows up in a process listing.
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "connections.json"
        file.touch(mode=0o600)
        file.write_text(json.dumps(connections))
        subprocess.run(
            ["airflow", "connections", "import", str(file), "--overwrite"],
            check=True,
            capture_output=True,
        )
    print(f"Stored Airflow connections: {', '.join(connections)}")


if __name__ == "__main__":
    main()
