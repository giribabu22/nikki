FROM python:3.11-slim-bookworm

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    QT_QPA_PLATFORM=offscreen \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DISPLAY=:99

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential portaudio19-dev libportaudio2 espeak-ng xvfb tini \
        libgl1 libegl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libglib2.0-0 libtk8.6 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home tester \
    && touch /home/tester/.Xauthority \
    && chown tester:tester /home/tester/.Xauthority
WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt pytest pytest-timeout \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY --chown=tester:tester . ./
RUN chown tester:tester /app

USER tester
ENTRYPOINT ["tini", "--", "sh", "-c", "Xvfb :99 -screen 0 1280x1024x24 -nolisten tcp >/dev/null 2>&1 & \"$@\"", "--"]
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--timeout=120", "--ignore=tests/test_every_intent.py"]
