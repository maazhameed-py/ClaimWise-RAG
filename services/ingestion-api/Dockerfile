FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY libs/common /app/libs/common
COPY services/ingestion-api /app/services/ingestion-api
RUN pip install /app/libs/common /app/services/ingestion-api \
    && useradd --system --uid 10001 app \
    && mkdir /uploads /documents && chown app /uploads /documents
USER app
EXPOSE 8003
CMD ["uvicorn", "ingestion_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8003"]
