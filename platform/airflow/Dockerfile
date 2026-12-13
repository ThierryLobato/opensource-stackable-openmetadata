FROM apache/airflow:3.4.1-python3.13

ARG ICEBERG_VERSION=1.12.0
ARG SPARK_SCALA=4.1_2.13
ENV PLATFORM_VENV=/opt/platform-venv

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jre-headless \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv

# dbt, the engines and the contract tooling live in their own uv-managed environment,
# installed from the lockfile, so their dependency tree never has to resolve against Airflow's.
COPY pyproject.toml uv.lock /opt/platform-runtime/
RUN UV_PROJECT_ENVIRONMENT="$PLATFORM_VENV" uv sync --frozen --no-cache \
        --project /opt/platform-runtime --python "$(command -v python)" \
    && jars="$("$PLATFORM_VENV/bin/python" -c 'import pyspark, pathlib; print(pathlib.Path(pyspark.__file__).parent / "jars")')" \
    && base=https://repo1.maven.org/maven2/org/apache/iceberg \
    && curl -fsSL -o "$jars/iceberg-spark-runtime-${SPARK_SCALA}-${ICEBERG_VERSION}.jar" \
        "$base/iceberg-spark-runtime-${SPARK_SCALA}/${ICEBERG_VERSION}/iceberg-spark-runtime-${SPARK_SCALA}-${ICEBERG_VERSION}.jar" \
    && curl -fsSL -o "$jars/iceberg-aws-bundle-${ICEBERG_VERSION}.jar" \
        "$base/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar" \
    && for tool in dbt datacontract dlt; do ln -s "$PLATFORM_VENV/bin/$tool" "/usr/local/bin/$tool"; done

# OpenMetadata ingestion needs its own interpreter and environment: its dependencies
# conflict with both Airflow's and dbt's.
ENV CATALOG_VENV=/opt/catalog-venv UV_PYTHON_INSTALL_DIR=/opt/uv-python
COPY catalog/pyproject.toml catalog/uv.lock /opt/catalog-runtime/
RUN UV_PROJECT_ENVIRONMENT="$CATALOG_VENV" uv sync --frozen --no-cache \
        --project /opt/catalog-runtime --python 3.11

# Where runs write; a volume mounted here takes over this owner.
RUN install -d -o airflow -g 0 /opt/platform/work

USER airflow
RUN "$PLATFORM_VENV/bin/python" -c "import duckdb; duckdb.sql('INSTALL httpfs; INSTALL iceberg')"
