FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

COPY --from=ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/app-venv PATH=/opt/app-venv/bin:$PATH
COPY pyproject.toml uv.lock /opt/app-runtime/
RUN uv sync --frozen --no-cache --project /opt/app-runtime \
    && useradd --create-home app

USER app
WORKDIR /app
EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.address", "0.0.0.0", "--server.port", "8501", \
     "--server.headless", "true", "--browser.gatherUsageStats", "false"]
