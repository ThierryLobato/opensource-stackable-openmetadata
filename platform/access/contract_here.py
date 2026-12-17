"""Print the path of a copy of a contract whose only server is this environment's Trino.

Where the test connects, and as a consequence who receives its token, is the platform's to
decide and not the contract's: the copy keeps the contract's rules and gets its server
from here.
"""

import os
import sys
import tempfile
from pathlib import Path

import yaml


def main() -> None:
    source, catalog, schema = sys.argv[1:]
    contract = yaml.safe_load(Path(source).read_text())
    contract["servers"] = [
        {
            "server": "trino",
            "type": "trino",
            "host": os.environ["TRINO_HOST"],
            "port": int(os.environ["TRINO_PORT"]),
            "catalog": catalog,
            "schema": schema,
        }
    ]
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as copy:
        yaml.safe_dump(contract, copy, sort_keys=False)
    print(copy.name)


if __name__ == "__main__":
    main()
