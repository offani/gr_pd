

# PDF Insights API

A production-ready FastAPI + LangGraph service to ingest a PDF (business/tabular), infer its business terminology, produce a concise executive summary, and surface prioritized insights (trends, anomalies, KPIs).

## Run

## Run (uv)

```bash
# Install uv (one-time)
pip install uv

# Create venv + install dependencies
uv sync

# (Optional) include Camelot extractor
# uv sync --extra camelot

# Set your API key
cp .env.example .env
# edit .env to set OPENAI_API_KEY

# Start API
uv run uvicorn app.main:app --host 0.0.0.0 --port 8080

