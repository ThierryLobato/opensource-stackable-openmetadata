#!/bin/sh
# OpenMetadata gets its own role that owns only its own database. Safe to run again.
set -eu
psql -v ON_ERROR_STOP=1 -v pw="$OPENMETADATA_DB_PASSWORD" -h postgres -U postgres <<'SQL'
SELECT 'CREATE ROLE openmetadata LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'openmetadata')\gexec
ALTER ROLE openmetadata PASSWORD :'pw';
SELECT 'CREATE DATABASE openmetadata OWNER openmetadata'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'openmetadata')\gexec
REVOKE CONNECT ON DATABASE openmetadata FROM PUBLIC;
SQL
