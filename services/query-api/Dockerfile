FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY libs/common /app/libs/common
COPY services/query-api /app/services/query-api
RUN pip install /app/libs/common /app/services/query-api \
    && useradd --system --uid 10001 app
USER app
EXPOSE 8000
CMD ["uvicorn", "query_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
