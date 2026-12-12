FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libsasl2-dev curl && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
RUN uv pip install --system --no-cache "openmetadata-ingestion[trino,dbt]==2.1.1.0"
