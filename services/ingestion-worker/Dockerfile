FROM python:3.12-slim

ARG SPARSE_MODEL=Qdrant/bm25
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 SPARSE_MODEL=${SPARSE_MODEL} \
    MODEL_CACHE_DIR=/models TIKTOKEN_CACHE_DIR=/models/tiktoken
WORKDIR /app

# Tesseract for scanned pages; the BM25 model and tokenizer are baked in their own layer so
# the worker needs no network at runtime and code changes don't re-download them.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 app \
    && pip install "fastembed>=0.4,<1" "tiktoken>=0.8" \
    && python -c "import os, tiktoken; from fastembed import SparseTextEmbedding; tiktoken.get_encoding('cl100k_base'); SparseTextEmbedding(os.environ['SPARSE_MODEL'], cache_dir='/models')" \
    && mkdir /uploads /documents \
    && chown -R app /models /uploads /documents

COPY libs/common /app/libs/common
COPY services/ingestion-worker /app/services/ingestion-worker
RUN pip install /app/libs/common /app/services/ingestion-worker

ENV HF_HUB_OFFLINE=1
USER app
EXPOSE 8002
CMD ["python", "-m", "ingestion_worker.worker"]
