FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATASPIRE_JSON_LOGS=1 \
    PORT=8765

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY config/ config/
COPY sql/ sql/
COPY engine/ engine/
COPY server/ server/
COPY web/ web/
COPY pyproject.toml README.md ./

RUN mkdir -p data/raw data/warehouse data/models data/reports

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8765/api/overview/health || exit 1

CMD ["python", "-m", "engine.cli", "serve", "--host", "0.0.0.0", "--port", "8765"]
