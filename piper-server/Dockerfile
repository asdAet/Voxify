FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIPER_HOST=0.0.0.0 \
    PIPER_PORT=5000 \
    PIPER_DATA_DIR=/data

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN useradd --system --uid 10001 --gid 0 --home-dir /app piper \
    && mkdir -p /data/voices \
    && chown -R piper:0 /app /data \
    && chmod -R g=u /app /data

USER piper

EXPOSE 5000

CMD ["python", "-m", "app.main"]
