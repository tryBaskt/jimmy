# Worker image for the research feed pipeline. Build from the repository root:
#   docker build -f services/research-feed/Dockerfile .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MIGRATIONS_DIR=/app/migrations

WORKDIR /app

COPY libs/jimmy-core /src/libs/jimmy-core
COPY services/research-feed /src/services/research-feed
RUN pip install /src/libs/jimmy-core /src/services/research-feed \
    && cp -r /src/services/research-feed/migrations /app/migrations \
    && rm -rf /src

RUN useradd --create-home --uid 10001 worker
USER worker

CMD ["python", "-m", "research_feed.worker"]
