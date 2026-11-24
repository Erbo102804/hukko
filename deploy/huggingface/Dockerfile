# ReelPilot on Hugging Face Spaces (Docker SDK). Built from the bundle made by scripts/deploy_hf.py:
#   Dockerfile, README.md, requirements.txt, reelpilot/
FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg fonts-dejavu-core fonts-roboto fonts-comfortaa \
        fonts-noto-color-emoji libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Spaces run the container as uid 1000; only $HOME and /tmp are writable (and not persistent)
RUN useradd --create-home --uid 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    REELPILOT_DATA=/home/user/data HF_HOME=/home/user/models \
    HOST=0.0.0.0 PORT=7860 FORWARDED_ALLOW_IPS=*

WORKDIR /home/user/app
COPY --chown=user requirements.txt .
RUN grep -v '^pytest' requirements.txt > req.txt && pip install --no-cache-dir --user -r req.txt
COPY --chown=user reelpilot ./reelpilot

EXPOSE 7860
CMD ["python", "-m", "reelpilot.web"]
