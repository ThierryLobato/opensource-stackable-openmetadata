#!/bin/sh
# Verify that every service answers and that each dbt target reaches the catalog.
set -u
cd "$(dirname "$0")/.."
failed=0

check() {
  name=$1
  shift
  if "$@" >/dev/null 2>&1; then
    echo "ok    $name"
  else
    echo "FAIL  $name"
    failed=1
  fi
}

port() { grep "^$1=" .env | cut -d= -f2; }

check "airflow api" curl -sf "http://localhost:$(port AIRFLOW_PORT)/api/v2/monitor/health"
check "trino" curl -sf "http://localhost:$(port TRINO_PORT)/v1/info"
check "lakekeeper" curl -sf "http://localhost:$(port LAKEKEEPER_PORT)/health"
check "object storage" docker compose exec -T s3 mc ready local
check "trino reads catalog" docker compose exec -T trino trino --execute "SHOW SCHEMAS FROM lake"
for target in duckdb trino spark; do
  check "dbt target $target" docker compose exec -T airflow-scheduler \
    dbt debug --target "$target" --project-dir /opt/platform/dbt
done

exit $failed
