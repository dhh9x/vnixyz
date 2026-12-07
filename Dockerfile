# VN100 Bottom & Uptrend Radar — Cloud 24/7 Docker Image (Render Free 512MB RAM & Docker Hosts)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
    PORT=7860

WORKDIR /app

# System libraries needed by numpy/pandas/scipy/pyarrow
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY vn100_tool.py backtest_audit.py ./
COPY vn100/ ./vn100/
COPY data/ ./data/
COPY outputs/ ./outputs/

RUN mkdir -p /app/data /app/outputs && chmod -R 777 /app/data /app/outputs

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT}/api/stream/status || exit 1

CMD ["sh", "-c", "uvicorn vn100.web_app:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
