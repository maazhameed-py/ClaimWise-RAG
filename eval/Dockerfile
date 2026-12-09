FROM python:3.12-slim
WORKDIR /eval
COPY eval/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV FASTEMBED_CACHE_PATH=/cache/fastembed
