FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/model-cache \
    TOKENIZERS_PARALLELISM=false \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2

WORKDIR /app

# Install CPU-only PyTorch
RUN pip install --no-cache-dir torch \
    --index-url https://download.pytorch.org/whl/cpu

# Copy application source and metadata
COPY pyproject.toml .
COPY app ./app

# Install application dependencies
RUN pip install --no-cache-dir . \
    && pip check

# Create non-root application user
RUN groupadd --gid 10001 sourcely \
    && useradd --uid 10001 --gid 10001 \
        --create-home sourcely

# Prepare writable data and model directories
RUN mkdir -p /app/data/raw \
    /app/data/vectordb \
    /app/model-cache \
    && chown -R 10001:10001 /app/data /app/model-cache

USER 10001:10001

EXPOSE 8002

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002"]