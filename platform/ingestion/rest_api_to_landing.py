"""Load resources from a REST API into the landing zone as Parquet files."""

import argparse
import os

import dlt
from dlt.sources.rest_api import rest_api_source


def run(
    domain: str, product: str, base_url: str, resources: list[str], params: dict[str, str]
) -> None:
    source = rest_api_source(
        {
            "client": {"base_url": base_url},
            "resource_defaults": {
                "write_disposition": "append",
                "endpoint": {"params": params},
            },
            "resources": resources,
        }
    )
    destination = dlt.destinations.filesystem(
        # The key reaches the domain's own part of the landing zone and nothing else.
        bucket_url=f"s3://{os.environ['LANDING_BUCKET']}/{domain}",
        credentials={
            "aws_access_key_id": os.environ["S3_ACCESS_KEY"],
            "aws_secret_access_key": os.environ["S3_SECRET_KEY"],
            "aws_session_token": os.environ["S3_SESSION_TOKEN"],
            "endpoint_url": os.environ["S3_ENDPOINT"],
        },
    )
    pipeline = dlt.pipeline(
        pipeline_name=f"landing__{product}",
        destination=destination,
        dataset_name=product,
    )
    load_info = pipeline.run(source, loader_file_format="parquet")
    load_info.raise_on_failed_jobs()
    print(load_info)
    # Silver is the latest load, so an empty answer would empty the product.
    counts = pipeline.last_trace.last_normalize_info.row_counts
    empty = [resource for resource in resources if not counts.get(resource)]
    if empty:
        raise SystemExit(f"the source returned no rows for {', '.join(empty)}")


def parse_params(pairs: list[str]) -> dict[str, str]:
    return dict(pair.split("=", 1) for pair in pairs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--product", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--resource", action="append", required=True, dest="resources")
    parser.add_argument("--param", action="append", default=[], dest="params")
    args = parser.parse_args()
    run(args.domain, args.product, args.base_url, args.resources, parse_params(args.params))


if __name__ == "__main__":
    main()
