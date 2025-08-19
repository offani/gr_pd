# app/pdf_extract.py
from __future__ import annotations

import io
import tempfile
import importlib
from typing import Any, Dict, List, Optional, Tuple

import fitz  # PyMuPDF
import numpy as np
import pandas as pd
import pdfplumber

from app.config import settings


# ---------------------------
# Optional backends discovery
# ---------------------------

def _try_camelot():
    """Return the camelot module if available, else None."""
    try:
        return importlib.import_module("camelot")
    except Exception:
        return None


def _try_tesseract():
    """
    Return a (pytesseract, PIL.Image) tuple if both are available, else (None, None).
    Using a function to mirror Camelot's pattern.
    """
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        return pytesseract, Image
    except Exception:
        return None, None


# ---------------------------
# Public API
# ---------------------------

def read_pdf_bytes(pdf_bytes: bytes, pages: Optional[List[int]] = None) -> Dict[str, Any]:
    """
    Robust extraction for generic business PDFs (text-only, tables, mixed, or scanned):

      1) Page-count validation via PyMuPDF (hard cap).
      2) Text + tables via pdfplumber across selected pages (ALL pages if `pages` is None).
      3) Optional Camelot augmentation (lattice/stream) if installed.
      4) Optional OCR fallback (Tesseract) if **no text** was extracted.
      5) Guardrail on total table rows.

    Args:
        pdf_bytes: raw PDF bytes
        pages: optional 0-indexed page list (None => all pages)

    Returns:
        {
          "text": str,
          "pages_text": List[str],
          "tables": List[pd.DataFrame],
          "meta": {
            "pages_total": int,
            "pages_processed": int,
            "pages_selected": List[int],
            "pages_requested_raw": Optional[List[int]],
            "pages_invalid": List[int],
            "tables_detected": int,
            "tables_trimmed": bool (optional),
            "chars": int,
            "camelot_used": bool (optional),
            "ocr_used": bool (optional),
          }
        }
    """
    # ---- 1) Hard cap on pages
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        pages_total = doc.page_count
        if pages_total > settings.MAX_PAGES:
            raise ValueError(f"PDF has {pages_total} pages; max is {settings.MAX_PAGES}.")

    # ---- Robust page selection + transparency
    selected_pages, requested_raw, invalid_pages = _sanitize_pages(pages, pages_total)

    # ---- 2) Text + tables via pdfplumber (selected pages only)
    pages_text: List[str] = []
    all_tables: List[pd.DataFrame] = []
    camelot_used = False
    ocr_used = False

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pi in selected_pages:
            page = pdf.pages[pi]

            # Text
            try:
                txt = page.extract_text() or ""
            except Exception:
                txt = ""
            pages_text.append(txt)

            # Tables with pdfplumber
            try:
                tbs = page.extract_tables()
                for t in tbs or []:
                    df = _table_to_df(t)
                    if not _is_useless_table(df):
                        all_tables.append(df)
            except Exception:
                # best-effort extraction
                pass

    # ---- 3) Augment tables with Camelot (if installed)
    all_tables, camelot_used = _augment_tables_with_camelot(
        pdf_bytes=pdf_bytes,
        selected_pages=selected_pages,
        existing=all_tables,
    )

    # Prepare combined text so far
    text = "\n\n".join(pages_text)

    # ---- 4) Fallback OCR only if NO text was extracted AND OCR stack available
    if (not any(pages_text)) or (len(text.strip()) == 0):
        pytesseract, Image = _try_tesseract()
        if pytesseract and Image:
            ocr_texts, ocr_used = _ocr_pages_with_tesseract(
                pdf_bytes=pdf_bytes,
                selected_pages=selected_pages,
                dpi=200,
                pytesseract=pytesseract,
                Image=Image,
            )
            # replace pages_text/text with OCR result
            pages_text = ocr_texts
            text = "\n\n".join(pages_text)

    # ---- 5) Guardrail on total rows across tables
    rows_total = sum(len(df) for df in all_tables)
    meta_trimmed = False
    if rows_total > settings.MAX_TABLE_ROWS:
        trimmed: List[pd.DataFrame] = []
        remaining = settings.MAX_TABLE_ROWS
        # Keep larger tables first
        for df in sorted(all_tables, key=lambda d: len(d), reverse=True):
            if remaining <= 0:
                break
            take = min(len(df), remaining)
            trimmed.append(df.iloc[:take].copy())
            remaining -= take
        all_tables = trimmed
        meta_trimmed = True

    # ---- Build meta
    meta: Dict[str, Any] = {
        "pages_total": pages_total,
        "pages_processed": len(selected_pages),
        "pages_selected": selected_pages,        # what we actually parsed
        "pages_requested_raw": requested_raw,    # what the user sent (or None)
        "pages_invalid": invalid_pages,          # out-of-range requests
        "tables_detected": len(all_tables),
        "chars": len(text),
    }
    if camelot_used:
        meta["camelot_used"] = True
    if ocr_used:
        meta["ocr_used"] = True
    if meta_trimmed:
        meta["tables_trimmed"] = True

    return {
        "text": text,
        "pages_text": pages_text,
        "tables": all_tables,
        "meta": meta,
    }


# ---------------------------
# Helpers (consistent styles)
# ---------------------------

def _sanitize_pages(pages: Optional[List[int]], pages_total: int) -> tuple[List[int], Optional[List[int]], List[int]]:
    """
    Normalize requested pages into a sorted, unique, valid 0-indexed list.
    Returns: (selected_pages, requested_pages_raw, invalid_pages)
    - If pages is None => all pages
    - invalid_pages are those <0 or >= pages_total
    """
    if pages is None:
        return list(range(pages_total)), None, []

    requested_raw = list(pages)
    valid = sorted({p for p in requested_raw if 0 <= p < pages_total})
    invalid = sorted({p for p in requested_raw if not (0 <= p < pages_total)})
    return valid, requested_raw, invalid


def _augment_tables_with_camelot(
    pdf_bytes: bytes,
    selected_pages: List[int],
    existing: List[pd.DataFrame],
) -> tuple[List[pd.DataFrame], bool]:
    """
    If Camelot is available, attempt to recover additional tables (lattice + stream)
    for the selected pages. Returns (tables, camelot_used_flag).
    """
    camelot = _try_camelot()
    if not camelot or not selected_pages:
        return existing, False

    augmented = list(existing)
    camelot_used = False

    try:
        # Camelot needs a file path; write to a temp file
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmpf:
            tmpf.write(pdf_bytes)
            tmpf.flush()

            # Camelot uses 1-indexed page spec
            page_spec = ",".join(str(p + 1) for p in selected_pages)

            # Try lattice first (grid lines), then stream (whitespace)
            lattice = []
            stream = []
            try:
                lattice = camelot.read_pdf(tmpf.name, flavor="lattice", pages=page_spec)  # type: ignore
            except Exception:
                lattice = []
            try:
                stream = camelot.read_pdf(tmpf.name, flavor="stream", pages=page_spec)  # type: ignore
            except Exception:
                stream = []

            for table in list(lattice or []) + list(stream or []):
                try:
                    df = table.df  # type: ignore
                    # --- make columns unique & clean ---
                    df.columns = _make_unique_columns([str(c).strip() for c in df.columns])
                    df = df.replace({r"^\s*$": np.nan}, regex=True).dropna(how="all")
                    if not _is_useless_table(df):
                        augmented.append(df)
                        camelot_used = True
                except Exception:
                    # best-effort
                    continue
    except Exception:
        # Ignore Camelot failures silently
        pass

    return augmented, camelot_used


def _ocr_pages_with_tesseract(
    pdf_bytes: bytes,
    selected_pages: List[int],
    dpi: int,
    pytesseract,  # from _try_tesseract()
    Image,        # from _try_tesseract()
) -> tuple[List[str], bool]:
    """
    Rasterize selected pages via PyMuPDF at given DPI and OCR with Tesseract.
    Returns (pages_text, ocr_used_flag).
    """
    ocr_texts: List[str] = []
    try:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            for pi in selected_pages:
                try:
                    page = doc.load_page(pi)
                    pix = page.get_pixmap(dpi=dpi)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    txt = pytesseract.image_to_string(img) or ""
                except Exception:
                    txt = ""
                ocr_texts.append(txt)
        return ocr_texts, True
    except Exception:
        return ocr_texts, False


def _make_unique_columns(cols: List[str]) -> List[str]:
    """
    Ensure all column names are non-empty and unique.
    - Empty/whitespace => 'col_{i}'
    - Duplicates get suffixes: '__2', '__3', ...
    """
    base = [str(c).strip() for c in cols]
    for i, c in enumerate(base):
        if c == "":
            base[i] = f"col_{i}"

    seen: Dict[str, int] = {}
    out: List[str] = []
    for c in base:
        if c not in seen:
            seen[c] = 1
            out.append(c)
        else:
            seen[c] += 1
            out.append(f"{c}__{seen[c]}")
    return out


def _table_to_df(table: List[List[str]]) -> pd.DataFrame:
    """
    Convert a raw table (list of rows) into a DataFrame using a heuristic:
      - Remove fully empty rows.
      - Pick the first non-empty row (among first 5) with the highest unique cell count as header.
      - Make header names unique/non-empty.
      - Coerce empty cells to NaN and drop all-NaN rows.
    """
    rows = [[(c or "").strip() for c in row] for row in (table or [])]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return pd.DataFrame()

    header_idx = max(range(min(5, len(rows))), key=lambda i: len(set(rows[i])))
    header = rows[header_idx]
    body = rows[header_idx + 1 :]
    df = pd.DataFrame(body, columns=_make_unique_columns(header))
    df = df.replace({r"^\s*$": np.nan}, regex=True).dropna(how="all")
    return df


def _is_useless_table(df: pd.DataFrame) -> bool:
    """Filter out tiny layout artifacts and empty frames."""
    if df is None or df.empty:
        return True
    if df.shape[0] <= 1 and df.shape[1] <= 1:
        return True
    return False
