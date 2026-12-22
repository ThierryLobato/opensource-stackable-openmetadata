FROM apache/airflow:3.4.1-python3.13@sha256:027275fd9c9e4a646b4a91e1b2a0cf4cf3bf04b3c6a7f22e7894f1d04ede55f7

ARG ICEBERG_VERSION=1.12.0
ARG SPARK_SCALA=4.1_2.13
# The checksums Maven Central publishes for these two jars; they change with the versions above.
ARG ICEBERG_SPARK_SHA256=3123c3798af642dd537230923548e013ef41cc28b6626e5225808cf5670a0f82
ARG ICEBERG_AWS_SHA256=dd7e49ffa4ac9b215bed846581991259e3aec9bb2fa08d6cec029c46cd66d957
# Spark reads the Parquet files in landing over s3a: the Hadoop S3A file system and the two AWS
# SDK modules it needs that the Iceberg bundle leaves out, in that bundle's SDK version.
ARG HADOOP_AWS_VERSION=3.4.2
ARG AWS_SDK_VERSION=2.54.17
ARG HADOOP_AWS_SHA256=d2d24e6b715b5656b9d238bf13b6682a07e2004dd36aad74a73aeb854319f4d9
ARG AWS_TRANSFER_SHA256=7bef0ea4efd5e0860bab63e08317040951edb51b72a5be734284c28b8324ab87
ARG AWS_APACHE_CLIENT_SHA256=0b00ae3d55c3d1213ca47b5651dc4c2a0080fc9b6192dde3d53c3da6c1811bcb
ENV PLATFORM_VENV=/opt/platform-venv

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jre-headless \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 /uv /usr/local/bin/uv

# dbt, the engines and the contract tooling live in their own uv-managed environment,
# installed from the lockfile, so their dependency tree never has to resolve against Airflow's.
COPY pyproject.toml uv.lock /opt/platform-runtime/
RUN UV_PROJECT_ENVIRONMENT="$PLATFORM_VENV" uv sync --frozen --no-cache \
        --project /opt/platform-runtime --python "$(command -v python)" \
    && jars="$("$PLATFORM_VENV/bin/python" -c 'import pyspark, pathlib; print(pathlib.Path(pyspark.__file__).parent / "jars")')" \
    && base=https://repo1.maven.org/maven2/org/apache/iceberg \
    && curl -fsSL --retry 5 --retry-delay 15 -o "$jars/iceberg-spark-runtime-${SPARK_SCALA}-${ICEBERG_VERSION}.jar" \
        "$base/iceberg-spark-runtime-${SPARK_SCALA}/${ICEBERG_VERSION}/iceberg-spark-runtime-${SPARK_SCALA}-${ICEBERG_VERSION}.jar" \
    && curl -fsSL --retry 5 --retry-delay 15 -o "$jars/iceberg-aws-bundle-${ICEBERG_VERSION}.jar" \
        "$base/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar" \
    && echo "${ICEBERG_SPARK_SHA256}  $jars/iceberg-spark-runtime-${SPARK_SCALA}-${ICEBERG_VERSION}.jar" | sha256sum -c - \
    && echo "${ICEBERG_AWS_SHA256}  $jars/iceberg-aws-bundle-${ICEBERG_VERSION}.jar" | sha256sum -c - \
    && maven=https://repo1.maven.org/maven2 \
    && curl -fsSL --retry 5 --retry-delay 15 -o "$jars/hadoop-aws-${HADOOP_AWS_VERSION}.jar" \
        "$maven/org/apache/hadoop/hadoop-aws/${HADOOP_AWS_VERSION}/hadoop-aws-${HADOOP_AWS_VERSION}.jar" \
    && curl -fsSL --retry 5 --retry-delay 15 -o "$jars/s3-transfer-manager-${AWS_SDK_VERSION}.jar" \
        "$maven/software/amazon/awssdk/s3-transfer-manager/${AWS_SDK_VERSION}/s3-transfer-manager-${AWS_SDK_VERSION}.jar" \
    && curl -fsSL --retry 5 --retry-delay 15 -o "$jars/apache-client-${AWS_SDK_VERSION}.jar" \
        "$maven/software/amazon/awssdk/apache-client/${AWS_SDK_VERSION}/apache-client-${AWS_SDK_VERSION}.jar" \
    && echo "${HADOOP_AWS_SHA256}  $jars/hadoop-aws-${HADOOP_AWS_VERSION}.jar" | sha256sum -c - \
    && echo "${AWS_TRANSFER_SHA256}  $jars/s3-transfer-manager-${AWS_SDK_VERSION}.jar" | sha256sum -c - \
    && echo "${AWS_APACHE_CLIENT_SHA256}  $jars/apache-client-${AWS_SDK_VERSION}.jar" | sha256sum -c - \
    && for tool in dbt datacontract dlt; do ln -s "$PLATFORM_VENV/bin/$tool" "/usr/local/bin/$tool"; done

# OpenMetadata ingestion needs its own interpreter and environment: its dependencies
# conflict with both Airflow's and dbt's.
ENV CATALOG_VENV=/opt/catalog-venv UV_PYTHON_INSTALL_DIR=/opt/uv-python
COPY catalog/pyproject.toml catalog/uv.lock /opt/catalog-runtime/
RUN UV_PROJECT_ENVIRONMENT="$CATALOG_VENV" uv sync --frozen --no-cache \
        --project /opt/catalog-runtime --python 3.11.18

# Where runs write; a volume mounted here takes over this owner.
RUN install -d -o airflow -g 0 /opt/platform/work

USER airflow
# iceberg loads avro, and fetches it from the internet in every task when it is not here.
RUN "$PLATFORM_VENV/bin/python" -c "import duckdb; duckdb.sql('INSTALL httpfs; INSTALL avro; INSTALL iceberg')"
