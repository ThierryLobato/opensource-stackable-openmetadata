#!/bin/sh
# Create .env from .env.example, filling every empty value with a random secret.
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] && exit 0

while IFS= read -r line; do
  case "$line" in
    AIRFLOW_FERNET_KEY=) echo "AIRFLOW_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" ;;
    [A-Z]*=) echo "${line}$(openssl rand -hex 24)" ;;
    *) echo "$line" ;;
  esac
done < .env.example > .env
chmod 600 .env
echo "Created .env with generated secrets."
