FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy project metadata and Python source
COPY pyproject.toml .
COPY app.py .
COPY components ./components
COPY utils ./utils

# Install application dependencies
RUN pip install --no-cache-dir .

# Copy application resources
COPY .streamlit/ ./.streamlit/
COPY assets/ ./assets/
COPY Sourcely.png .

# Create a non-root application user
RUN groupadd --gid 10001 sourcely \
    && useradd --uid 10001 --gid 10001 \
        --create-home sourcely

USER 10001:10001

EXPOSE 8501

CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]