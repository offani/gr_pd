# Dockerfile
# ---- Build stage ----
    FROM python:3.11-slim AS build

    # Install system deps for PyMuPDF and optional Camelot (opencv/ghostscript are heavy; include if you use Camelot)
    RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential poppler-utils libxml2 libxslt1.1 libjpeg62-turbo \
        && rm -rf /var/lib/apt/lists/*
    
    # Install uv
    RUN pip install --no-cache-dir uv
    
    WORKDIR /app
    COPY pyproject.toml ./
    # If you enable extras: RUN uv sync --frozen --extra camelot
    RUN uv sync --frozen
    
    # ---- Runtime stage ----
    FROM python:3.11-slim AS runtime
    ENV PYTHONUNBUFFERED=1 \
        PYTHONDONTWRITEBYTECODE=1
    
    # System libs that PyMuPDF/pdfplumber rely on
    RUN apt-get update && apt-get install -y --no-install-recommends \
        libjpeg62-turbo libxml2 libxslt1.1 poppler-utils \
        && rm -rf /var/lib/apt/lists/*
    
    # Install uv in runtime to leverage uv run
    RUN pip install --no-cache-dir uv
    
    WORKDIR /app
    COPY --from=build /root/.cache/uv /root/.cache/uv
    COPY pyproject.toml ./
    RUN uv sync --frozen --no-dev
    
    # Copy source
    COPY app ./app
    
    EXPOSE 8080
    # Use uvicorn via uv run (reads deps from .venv created by uv sync)
    CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
    