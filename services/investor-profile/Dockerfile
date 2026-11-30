# Worker image for the investor profile pipeline. Build from the repository root:
#   docker build -f services/investor-profile/Dockerfile .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MIGRATIONS_DIR=/app/migrations

WORKDIR /app

COPY libs/jimmy-core /src/libs/jimmy-core
COPY services/investor-profile /src/services/investor-profile
RUN pip install /src/libs/jimmy-core /src/services/investor-profile \
    && cp -r /src/services/investor-profile/migrations /app/migrations \
    && rm -rf /src

RUN useradd --create-home --uid 10001 worker
USER worker

CMD ["python", "-m", "investor_profile.worker"]
