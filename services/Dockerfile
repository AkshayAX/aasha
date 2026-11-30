# One image recipe for every backend service: `docker build --build-arg SERVICE=user_service services/`
FROM python:3.12-slim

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
COPY ${SERVICE}/app ./app

RUN useradd --create-home --uid 1000 aasha && mkdir -p /data/uploads && chown -R aasha /data
USER aasha

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
