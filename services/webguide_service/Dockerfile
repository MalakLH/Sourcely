FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy project metadata and application source
COPY pyproject.toml .
COPY __init__.py .
COPY app ./app

# Install application and dependencies
RUN pip install --no-cache-dir .

# Create a non-root application user
RUN groupadd --gid 10001 sourcely \
    && useradd --uid 10001 --gid 10001 \
        --create-home sourcely

USER 10001:10001

EXPOSE 8003

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8003"]