# ReelPilot web cabinet + editing engine
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    REELPILOT_DATA=/data HF_HOME=/data/models HOST=0.0.0.0 PORT=8000

# ffmpeg for editing; fonts with Cyrillic for captions; colour emoji
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg fonts-dejavu-core fonts-roboto fonts-comfortaa \
        fonts-noto-color-emoji libglib2.0-0 tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY src/reelpilot/requirements.txt /app/requirements.txt
RUN grep -v '^pytest' requirements.txt > req.txt && pip install --no-cache-dir -r req.txt

COPY src/reelpilot /app/reelpilot
RUN rm -rf /app/reelpilot/.venv && useradd --create-home --uid 10001 reelpilot \
    && mkdir -p /data && chown reelpilot /data
USER reelpilot
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"
ENTRYPOINT ["tini", "--"]
CMD ["python", "-m", "reelpilot.web"]
