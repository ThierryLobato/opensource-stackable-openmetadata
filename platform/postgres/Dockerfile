FROM postgres:17@sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9

# pg_parquet lets Postgres copy Parquet files from object storage, which is how a product on
# Postgres reads the landing zone. The PostgreSQL project does not package it; it comes from
# the Pigsty repository, with the repository key and the package pinned.
ARG PG_PARQUET_VERSION=0.6.2-1PGSTY~trixie
ARG PIGSTY_KEY_SHA256=17b9c7727c3a4d3b77463299ade471b28a8ba97da263e6bbb02986a578de0882
RUN set -eu; \
    apt-get update; \
    apt-get install -y --no-install-recommends curl ca-certificates gnupg; \
    curl -fsSL --retry 5 --retry-delay 15 -o /tmp/pigsty.key https://repo.pigsty.io/key; \
    echo "${PIGSTY_KEY_SHA256}  /tmp/pigsty.key" | sha256sum -c -; \
    gpg --dearmor -o /etc/apt/keyrings/pigsty.gpg /tmp/pigsty.key; \
    echo "deb [signed-by=/etc/apt/keyrings/pigsty.gpg] https://repo.pigsty.io/apt/pgsql/trixie trixie main" \
        > /etc/apt/sources.list.d/pigsty.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends "postgresql-17-pg-parquet=${PG_PARQUET_VERSION}"; \
    apt-get purge -y --auto-remove curl gnupg; \
    rm -rf /var/lib/apt/lists/* /tmp/pigsty.key /etc/apt/sources.list.d/pigsty.list
