"""Leave what a run made for the catalog sync.

    publish_artifacts.py <bucket> <directory> <path> <file>...

Copies the named files that exist under the directory to the bucket, under the
product's path, with the key of the product's domain. A file the run did not make is
skipped: a build that failed early has no manifest.
"""

import os
import sys
from pathlib import Path

import boto3


def main() -> None:
    bucket, directory, path, *files = sys.argv[1:]
    store = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=os.environ["ARTIFACTS_KEY"],
        aws_secret_access_key=os.environ["ARTIFACTS_SECRET"],
        aws_session_token=os.environ["ARTIFACTS_TOKEN"],
    )
    for name in files:
        file = Path(directory) / name
        if file.is_file():
            store.upload_file(str(file), bucket, f"{path}/{name}")
            print(f"artifacts: published {path}/{name}")


if __name__ == "__main__":
    main()
