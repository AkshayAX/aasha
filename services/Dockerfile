# One image recipe for every backend service:
#   docker build --build-arg SERVICE=user_service services/                 # runtime image (default)
#   docker build --build-arg SERVICE=user_service --target test services/   # + test tooling and tests
FROM python:3.12-slim AS base
ARG SERVICE
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app
WORKDIR /app
COPY common/requirements.txt /tmp/common.txt
COPY ${SERVICE}/requirements.txt /tmp/service.txt
RUN pip install -r /tmp/common.txt -r /tmp/service.txt
COPY common/aasha_common ./aasha_common
# app/ plus, where present, alembic.ini + migrations/ and reference/ data (tests stay out of the runtime image)
COPY ${SERVICE}/ /src/
RUN cp -r /src/app ./app \
 && if [ -d /src/migrations ]; then cp -r /src/migrations /src/alembic.ini ./; fi \
 && if [ -d /src/reference ]; then cp -r /src/reference ./; fi \
 && rm -rf /src

# Optional per-service ETL dependencies (requirements-etl.txt), kept out of the API image.
FROM base AS etl
ARG SERVICE
COPY ${SERVICE}/requirements*.txt /tmp/req/
RUN if [ -f /tmp/req/requirements-etl.txt ]; then pip install -r /tmp/req/requirements-etl.txt; fi

# One-shot jobs: migrations, seeding, boundary loads (python -m app.cli ...)
FROM etl AS tools
RUN useradd --create-home --uid 1000 aasha && mkdir -p /data/boundaries && chown -R aasha /data
USER aasha

FROM etl AS test
ARG SERVICE
COPY requirements-dev.txt /tmp/dev.txt
RUN pip install -r /tmp/dev.txt
COPY pyproject.toml ./
COPY common/testing ./testing
COPY ${SERVICE}/tests ./tests
ENV ENVIRONMENT=test
CMD ["pytest"]

FROM base AS runtime
RUN useradd --create-home --uid 1000 aasha && mkdir -p /data/uploads /data/mail-outbox && chown -R aasha /data
USER aasha
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
