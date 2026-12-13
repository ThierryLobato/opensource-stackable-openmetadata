"""Runs in an Airflow container or in a pod on the cluster: prove that the landing zone
keys of one domain stop at that domain.

Uses the keys the access sync hands the domain sales, and tries them on the part of the
landing zone that belongs to finance.

Prints what went wrong and exits non-zero if an expectation fails.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable

import boto3
from botocore.exceptions import ClientError

BUCKET = os.environ["LANDING_BUCKET"]
OWN, OTHER = "sales/_probe/object", "finance/_probe/object"


def key(kind: str) -> dict[str, str]:
    # On the cluster the keys come from Secrets, not from Airflow.
    variable = f"LANDING_{kind.upper()}"
    if f"{variable}_KEY" in os.environ:
        return {
            "aws_access_key_id": os.environ[f"{variable}_KEY"],
            "aws_secret_access_key": os.environ[f"{variable}_SECRET"],
            "aws_session_token": os.environ[f"{variable}_TOKEN"],
        }
    command = ["airflow", "connections", "get", f"landing_sales_{kind}", "-o", "json"]
    lines = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
    connection = json.loads(next(line for line in reversed(lines) if line.startswith("[")))[0]
    return {
        "aws_access_key_id": connection["login"],
        "aws_secret_access_key": connection["password"],
        "aws_session_token": connection["extra_dejson"]["session_token"],
    }


def client(kind: str) -> "boto3.client":
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ["S3_REGION"],
        **key(kind),
    )


def refused(call: Callable[[], object]) -> bool:
    try:
        call()
    except ClientError as error:
        return error.response["Error"]["Code"] == "AccessDenied"
    return False


def allowed(call: Callable[[], object]) -> bool:
    try:
        call()
    except ClientError:
        return False
    return True


def main() -> int:
    writer, reader = client("writer"), client("reader")
    checks = {
        "writer writes its own domain": allowed(
            lambda: writer.put_object(Bucket=BUCKET, Key=OWN, Body=b"probe")
        ),
        "reader reads its own domain": allowed(lambda: reader.get_object(Bucket=BUCKET, Key=OWN)),
        "reader lists its own domain": allowed(
            lambda: reader.list_objects_v2(Bucket=BUCKET, Prefix="sales/_probe/")
        ),
        "reader cannot write": refused(
            lambda: reader.put_object(Bucket=BUCKET, Key=OWN, Body=b"probe")
        ),
        "reader cannot delete": refused(lambda: reader.delete_object(Bucket=BUCKET, Key=OWN)),
        "writer cannot write another domain": refused(
            lambda: writer.put_object(Bucket=BUCKET, Key=OTHER, Body=b"probe")
        ),
        "writer cannot list another domain": refused(
            lambda: writer.list_objects_v2(Bucket=BUCKET, Prefix="finance/")
        ),
        "reader cannot read another domain": refused(
            lambda: reader.get_object(Bucket=BUCKET, Key=OTHER)
        ),
        "reader cannot list another domain": refused(
            lambda: reader.list_objects_v2(Bucket=BUCKET, Prefix="finance/")
        ),
        "reader cannot list the whole landing zone": refused(
            lambda: reader.list_objects_v2(Bucket=BUCKET)
        ),
        "writer removes what it wrote": allowed(
            lambda: writer.delete_object(Bucket=BUCKET, Key=OWN)
        ),
    }
    failures = [name for name, ok in checks.items() if not ok]
    print("\n".join(f"landing zone: expected that the {name}" for name in failures))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
