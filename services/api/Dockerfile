# Built from the repo root by GitHub Actions. The Lambdas use this image too, with their own start command
# (infra/modules/queue-worker).
FROM python:3.14-slim
WORKDIR /app
COPY libs/jimmy-common libs/jimmy-common
COPY services/api services/api
RUN pip install --no-cache-dir ./libs/jimmy-common "./services/api[lambda]"
RUN useradd --system app
USER app
EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
