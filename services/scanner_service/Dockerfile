FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install runtime system dependencies
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# Copy project files
COPY pyproject.toml .
COPY app ./app

# Install Python dependencies
RUN pip install --no-cache-dir . \
    && pip check

# Create non-root user
RUN groupadd --gid 10001 sourcely \
    && useradd --uid 10001 --gid 10001 \
        --create-home sourcely

USER 10001:10001

EXPOSE 8004

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8004"]