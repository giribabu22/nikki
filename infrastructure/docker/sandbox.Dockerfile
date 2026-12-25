# Minimal non-root Linux execution sandbox for Nikki agent tasks.
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/nikki

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        nodejs \
        npm \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 nikki \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/nikki --shell /bin/bash nikki \
    && mkdir -p /workspace \
    && chown -R nikki:nikki /workspace /home/nikki

WORKDIR /workspace

USER nikki

CMD ["sleep", "infinity"]
