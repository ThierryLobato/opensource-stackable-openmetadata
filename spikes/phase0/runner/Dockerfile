FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
RUN uv pip install --system --no-cache \
    dbt-core==1.12.8 dbt-duckdb==1.11.1 dbt-trino==1.12.0 \
    duckdb polars pyiceberg[s3fs,pyarrow] datacontract-cli[trino]==1.2.12
