FROM python:3.12-slim

ARG EMBED_MODEL=BAAI/bge-small-en-v1.5
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 EMBED_MODEL=${EMBED_MODEL} MODEL_CACHE_DIR=/models
WORKDIR /app

# Bake the model into its own layer before the code, so code changes don't re-download it.
RUN useradd --system --uid 10001 app \
    && pip install "fastembed>=0.4,<1" \
    && python -c "import os; from fastembed import SparseTextEmbedding, TextEmbedding; TextEmbedding(os.environ['EMBED_MODEL'], cache_dir='/models'); SparseTextEmbedding('Qdrant/bm25', cache_dir='/models')" \
    && chown -R app /models

COPY libs/common /app/libs/common
COPY services/embedder /app/services/embedder
RUN pip install /app/libs/common /app/services/embedder

ENV HF_HUB_OFFLINE=1
USER app
EXPOSE 8001
CMD ["uvicorn", "embedder.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
