

from fastapi import HTTPException, UploadFile
from app.config import settings

def ensure_pdf_limits(file: UploadFile):
    if file.content_type not in ("application/pdf", "application/x-pdf"):
        raise HTTPException(status_code=415, detail="Unsupported file type (expected PDF).")
    size = 0
    # FastAPI doesn't expose size directly; rely on SpooledTemporaryFile tell/seek after read by route.
    # The route enforces MAX_PDF_MB after reading bytes.
    return True


def bytes_limit_guard(pdf_bytes: bytes):
    mb = len(pdf_bytes) / (1024 * 1024)
    if mb > settings.MAX_PDF_MB:
        raise HTTPException(status_code=413, detail=f"PDF is {mb:.1f} MB; max is {settings.MAX_PDF_MB} MB.")
