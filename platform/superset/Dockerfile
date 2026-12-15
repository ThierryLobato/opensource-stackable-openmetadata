FROM apache/superset:6.1.0@sha256:16b50bbef6648912a79e3293d418fefa743ce555d36c5af6b85d859119ed7f88

USER root
# The image ships an older uv that does not know the Python vend runs on.
COPY --from=ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 /uv /opt/uv/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
COPY requirements.txt requirements-vend.txt /opt/superset-requirements/
RUN /opt/uv/uv pip install --no-cache --python /app/.venv/bin/python \
        -r /opt/superset-requirements/requirements.txt \
    && /opt/uv/uv venv --no-cache --python 3.13.18 /opt/vend-venv \
    && /opt/uv/uv pip install --no-cache --python /opt/vend-venv/bin/python \
        -r /opt/superset-requirements/requirements-vend.txt
USER superset
