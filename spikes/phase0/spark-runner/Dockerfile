FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends default-jre-headless procps && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
RUN uv pip install --system --no-cache dbt-core==1.12.8 "dbt-spark[session]==1.11.1" pyspark==4.1.4
