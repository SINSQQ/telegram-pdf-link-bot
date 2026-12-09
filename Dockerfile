FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    PORT=8080

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && useradd --create-home --uid 10001 bot \
    && mkdir -p /data/files /data/tmp \
    && chown -R bot:bot /data /app

EXPOSE 8080

# Root only long enough to take ownership of the mounted volume, then drop to `bot`.
ENTRYPOINT ["/entrypoint.sh"]
