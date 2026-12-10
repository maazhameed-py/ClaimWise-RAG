FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY libs/common /app/libs/common
COPY services/llm-mock /app/services/llm-mock
RUN pip install /app/libs/common /app/services/llm-mock \
    && useradd --system --uid 10001 app
USER app
EXPOSE 8004
CMD ["uvicorn", "llm_mock.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8004"]
