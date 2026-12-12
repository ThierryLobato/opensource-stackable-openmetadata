#!/bin/sh
# Idempotent: bootstrapping twice answers 400, which is fine, and the warehouse is
# only created when the catalog does not list it yet.
set -eu
api=http://lakekeeper:8181/management/v1

code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$api/bootstrap" \
  -H 'Content-Type: application/json' --data '{"accept-terms-of-use": true}')
echo "bootstrap: $code"

if curl -sf "$api/warehouse" | grep -q "\"name\":\"$LAKE_WAREHOUSE\""; then
  echo "warehouse: exists"
  exit 0
fi

code=$(curl -s -o /tmp/warehouse.out -w '%{http_code}' -X POST "$api/warehouse" \
  -H 'Content-Type: application/json' --data @- <<JSON
{
  "warehouse-name": "$LAKE_WAREHOUSE",
  "project-id": "00000000-0000-0000-0000-000000000000",
  "storage-profile": {
    "type": "s3",
    "bucket": "$LAKE_BUCKET",
    "key-prefix": "warehouse",
    "endpoint": "http://s3:9000",
    "sts-endpoint": "http://s3:9000",
    "region": "$S3_REGION",
    "path-style-access": true,
    "flavor": "s3-compat",
    "sts-enabled": true
  },
  "storage-credential": {
    "type": "s3",
    "credential-type": "access-key",
    "access-key-id": "$S3_ACCESS_KEY",
    "secret-access-key": "$S3_SECRET_KEY"
  }
}
JSON
)
echo "warehouse: $code"
if [ "$code" != 201 ]; then
  cat /tmp/warehouse.out
  exit 1
fi
