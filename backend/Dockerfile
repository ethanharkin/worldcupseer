# Backend image — FastAPI API + the ingestion/model stack.
# The SAME image runs the scheduled refresh jobs (see the `scheduler` service in
# docker-compose.yml), which is why supercronic is installed here.
FROM python:3.14-slim

# System libs: build tools + libxml2/xslt so lxml (pulled in by the soccerdata
# scrapers) builds if a wheel isn't available; curl for fetching supercronic and
# for the container healthcheck. Kept lean, but we favour a reliable build over a
# few MB since this runs unattended while you're away.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libxml2-dev libxslt1-dev curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# supercronic: a container-friendly cron runner used by the scheduler service.
ARG SUPERCRONIC_VERSION=v0.2.33
RUN curl -fsSLo /usr/local/bin/supercronic \
      "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-amd64" \
    && chmod +x /usr/local/bin/supercronic

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# Install deps first for layer caching.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code (cli.py + app/). .dockerignore keeps .venv/data/caches out.
COPY . .

EXPOSE 8000

# Default command runs the API; the scheduler service overrides it in compose.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
