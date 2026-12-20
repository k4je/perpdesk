FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PERPDESK_HOST=0.0.0.0 \
    PERPDESK_PORT=8097 \
    PERPDESK_DATA_DIR=/data \
    PERPDESK_DB_PATH=/data/perpdesk.db \
    PERPDESK_BACKUP_DIR=/data/backups

WORKDIR /app

COPY pyproject.toml README.md ./
COPY perpdesk ./perpdesk

RUN mkdir -p /data /data/backups && \
    adduser --disabled-password --uid 1000 --gecos "" perpdesk && \
    chown -R perpdesk:perpdesk /app /data

USER perpdesk

EXPOSE 8097

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8097/healthz', timeout=3)"

CMD ["python3", "-m", "perpdesk", "serve"]
