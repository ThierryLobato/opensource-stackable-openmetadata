#!/bin/sh
# Buckets, and one identity per job with rights on exactly what that job touches.
# The root key is used here and nowhere else. Safe to run again.
set -eu
mc alias set local http://s3:9000 "$S3_ROOT_USER" "$S3_ROOT_PASSWORD" >/dev/null
mc mb --ignore-existing "local/$LAKE_BUCKET" "local/$LANDING_BUCKET" local/metastore local/artifacts

policy() {
  # policy <name> <bucket> <actions as a JSON list>
  cat > "/tmp/$1.json" <<JSON
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": $3,
    "Resource": ["arn:aws:s3:::$2", "arn:aws:s3:::$2/*"]
  }]
}
JSON
  mc admin policy create local "$1" "/tmp/$1.json"
}

identity() {
  # identity <access key> <secret> <policy>
  mc admin user add local "$1" "$2"
  # Attaching twice is an error, so detach first; that one may fail on a new identity.
  mc admin policy detach local "$3" --user "$1" >/dev/null 2>&1 || true
  mc admin policy attach local "$3" --user "$1"
}

policy lake-admin "$LAKE_BUCKET" '["s3:*"]'
policy landing-write "$LANDING_BUCKET" \
  '["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "s3:GetBucketLocation"]'
policy landing-read "$LANDING_BUCKET" '["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]'

identity lakekeeper "$S3_LAKEKEEPER_SECRET" lake-admin
identity ingestion "$S3_INGESTION_SECRET" landing-write
identity landing-reader "$S3_LANDING_READER_SECRET" landing-read
# What runs leave for the catalog sync. The access sync is the only holder of this key: it
# derives a key per domain that writes that domain's part, and one that reads.
policy artifacts artifacts '["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:GetBucketLocation"]'
identity artifacts "$S3_ARTIFACTS_SECRET" artifacts
# Postgres and Trino are servers: each reads landing with a key of its own, and which
# domain's part a product may read is decided in front of them.
identity warehouse "$S3_WAREHOUSE_SECRET" landing-read
# Trino also keeps what it knows about its landing tables in a bucket of its own.
cat > /tmp/trino-landing.json <<JSON
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow",
     "Action": ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"],
     "Resource": ["arn:aws:s3:::$LANDING_BUCKET", "arn:aws:s3:::$LANDING_BUCKET/*"]},
    {"Effect": "Allow",
     "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "s3:GetBucketLocation"],
     "Resource": ["arn:aws:s3:::metastore", "arn:aws:s3:::metastore/*"]}
  ]
}
JSON
mc admin policy create local trino-landing /tmp/trino-landing.json
identity trino "$S3_TRINO_SECRET" trino-landing
