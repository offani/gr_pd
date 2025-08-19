from __future__ import annotations
import os
import structlog
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from typing import Optional
from app.config import settings
from app.schemas import HealthResponse, SummarizeRequest, SummarizeResponse
from app.deps import ensure_pdf_limits, bytes_limit_guard
from app.pdf_extract import read_pdf_bytes
from app.analytics import normalize_tables
from app.graph import build_graph
import warnings
warnings.filterwarnings("ignore")
logger = structlog.get_logger(__name__)
graph = build_graph()

def create_app() -> FastAPI:
    app = FastAPI(title=settings.APP_NAME, version="1.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app

app = create_app()

@app.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse()

@app.post(f"{settings.API_V1_PREFIX}/summarize", response_model=SummarizeResponse)
async def summarize_pdf(
    file: UploadFile = File(..., description="PDF file"),
    req: SummarizeRequest = Depends(),
):
    ensure_pdf_limits(file)
    try:
        pdf_bytes = await file.read()
        bytes_limit_guard(pdf_bytes)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to read PDF: {e}")

    try:
        print(req.pages)
        extraction = read_pdf_bytes(pdf_bytes, pages=req.pages)
        norm_tables = normalize_tables(extraction["tables"])

        state = {
            # content
            "text": extraction["text"],
            "pages_text": extraction["pages_text"],
            "tables": [{"columns": [str(c) for c in df.columns],
                        "rows": df.astype(object).where(df.notna(), None).values.tolist()}
                       for df in norm_tables],
            "meta": extraction["meta"],
            # user steering
            "report_type": req.report_type,
            "user_prompt": req.user_prompt,
            "output_style": req.output_style,
            "sections": req.sections,
            "language": req.language,
            # context
            "assume_currency": req.assume_currency,
            "organization": req.organization,
        }

        result = graph.invoke(state)
# app/main.py (snippet inside summarize_pdf after graph.invoke)

        def _terms_to_md(terms: list[str]) -> str:
            if not terms:
                return ""
            return "\n".join(f"- {t}" for t in terms)

        result = graph.invoke(state)

        payload = SummarizeResponse(
            executive_summary=result.get("executive_summary", ""),
            key_points_md=result.get("key_points_md", ""),
            business_terminology_md=_terms_to_md(result.get("terminology", [])),
            insights_md=result.get("insights_md", ""),
            highlights_md=result.get("highlights_md", ""),
            inferred_report_type=result.get("inferred_report_type"),
            meta={
                **extraction.get("meta", {}),
                "file_name": file.filename,
                "pages_requested": req.pages,
                "currency_assumption": req.assume_currency,
                "report_type_input": req.report_type,
                "language": req.language,
            },
        )


        return JSONResponse(content=payload.model_dump())
    except ValidationError as ve:
        logger.exception("validation_error", err=str(ve))
        raise HTTPException(status_code=422, detail=str(ve))
    except Exception as e:
        logger.exception("processing_error", err=str(e))
        raise HTTPException(status_code=500, detail="Failed to process PDF")
