"""Runs in a pod like that of a product's task: prove what its code can not reach.

The pod has the labels and the account of a product's task and the identity of the domain
sales. What it finds in itself and what it can connect to is all a product's code has to
work with. That a key of sales stops at sales is what landing_access.py tries.

Prints what went wrong and exits non-zero if an expectation fails.
"""

import os
import socket
import sys
import time
from pathlib import Path

REACHES = {
    "the identity provider": ("keycloak", 8080),
    "the catalog": ("lakekeeper", 8181),
    "object storage": ("s3", 9000),
    "Trino": ("trino-coordinator", 8443),
}
REACHES_NOT = {
    "Airflow": ("airflow-webserver", 8080),
    "Postgres, where Airflow keeps its connections": ("postgres", 5432),
    "ClickHouse, for a task that does not build there": ("clickhouse", 8123),
    "the Kubernetes API": ("kubernetes.default", 443),
    "OpenMetadata": ("openmetadata-server", 8585),
    "Superset": ("superset-node", 8088),
    "the policy engine": ("opa-server", 8081),
    "the store of the catalog's rights": ("openfga", 8081),
}
TOKEN = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
# A cluster may need a moment to apply its network policies to a new pod.
SETTLE_SECONDS = 20


def connects(address: tuple[str, int]) -> bool:
    try:
        socket.create_connection(address, timeout=2).close()
    except OSError:
        return False
    return True


def exists(address: tuple[str, int]) -> bool:
    """Whether the name is known: a name that is wrong would pass for one out of reach."""
    try:
        socket.getaddrinfo(*address)
    except OSError:
        return False
    return True


def main() -> int:
    started = time.monotonic()
    while not all(map(connects, REACHES.values())) or any(map(connects, REACHES_NOT.values())):
        if time.monotonic() - started > SETTLE_SECONDS:
            break
        time.sleep(1)
    print(f"network policies hold after {time.monotonic() - started:.1f} seconds")
    checks = {
        "the pod has no Kubernetes token": not TOKEN.exists(),
        "no setting of Airflow is in the environment": not [
            name for name in os.environ if name.startswith(("AIRFLOW__", "METADATA_DATABASE"))
        ],
        **{f"reaches {name}": connects(address) for name, address in REACHES.items()},
        **{
            f"does not reach {name}": exists(address) and not connects(address)
            for name, address in REACHES_NOT.items()
        },
    }
    for name, passed in checks.items():
        print(f"{'ok  ' if passed else 'FAIL'}  {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
