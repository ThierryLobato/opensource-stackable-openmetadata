#!/bin/sh
# Every service gets its own role that owns only its own database; the superuser is
# used here and nowhere else. Safe to run again.
# DATABASES lists the names; the password of <name> comes from <NAME>_DB_PASSWORD.
set -eu
for name in $DATABASES; do
  variable="$(echo "$name" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD"
  password=$(eval "printf %s \"\${$variable:?$variable is not set, run: uv run poe env}\"")
  psql -q -v ON_ERROR_STOP=1 -v name="$name" -v pw="$password" -h postgres -U postgres <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'name')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'name')\gexec
ALTER ROLE :"name" PASSWORD :'pw';
SELECT format('CREATE DATABASE %I OWNER %I', :'name', :'name')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name')\gexec
REVOKE CONNECT ON DATABASE :"name" FROM PUBLIC;
SQL
  owner=$(psql -tA -h postgres -U postgres -v name="$name" <<'SQL'
SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = :'name';
SQL
)
  if [ "$owner" != "$name" ]; then
    echo "Database $name is owned by $owner: it was created by an older version of this stack." >&2
    echo "Run 'uv run poe clean' and start again; this deletes the local data." >&2
    exit 1
  fi
  echo "database $name: owned by role $name"
done

# The warehouse is more than a database of its own: it gets the roles that read it and the
# function that loads landing data into it.
case " $DATABASES " in
  *" warehouse "*)
    psql -q -v ON_ERROR_STOP=1 -h postgres -U postgres -d warehouse \
      -v bucket="${LANDING_BUCKET:?}" \
      -v trino_password="${WAREHOUSE_TRINO_PASSWORD:?WAREHOUSE_TRINO_PASSWORD is not set, run: uv run poe env}" \
      -v catalog_password="${WAREHOUSE_CATALOG_PASSWORD:?WAREHOUSE_CATALOG_PASSWORD is not set, run: uv run poe env}" \
      -f /warehouse.sql
    echo "warehouse: extension, roles and loading function in place"
    ;;
esac
