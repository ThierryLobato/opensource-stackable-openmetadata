FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/app-venv PATH=/opt/app-venv/bin:$PATH
COPY pyproject.toml uv.lock /opt/app-runtime/
RUN uv sync --frozen --no-cache --project /opt/app-runtime \
    && useradd --create-home app

USER app
WORKDIR /app
EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.address", "0.0.0.0", "--server.port", "8501", \
     "--server.headless", "true", "--browser.gatherUsageStats", "false"]
