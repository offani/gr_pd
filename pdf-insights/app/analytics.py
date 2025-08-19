

from __future__ import annotations
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd
import numpy as np
from scipy import stats


def normalize_tables(tables: List[pd.DataFrame]) -> List[pd.DataFrame]:
    normed: List[pd.DataFrame] = []
    for df in tables:
        if df.empty:
            continue
        # Strip column names and coerce numerics
        df = df.copy()
        df.columns = [str(c).strip() for c in df.columns]
        for col in df.columns:
            df[col] = df[col].apply(_maybe_to_number)
        normed.append(df)
    return normed


def detect_time_and_value_columns(df: pd.DataFrame) -> Tuple[Optional[str], List[str]]:
    # choose time-like column
    time_col: Optional[str] = None
    for col in df.columns:
        lc = col.lower()
        if any(k in lc for k in ["date", "month", "year", "quarter", "week", "period"]):
            time_col = col
            break
        # try parsing dates in any non-numeric columns
    if time_col is None:
        for col in df.columns:
            if df[col].dtype == "object":
                parsed = pd.to_datetime(df[col], errors="coerce", dayfirst=True)
                if parsed.notna().mean() > 0.8:
                    time_col = col
                    df[col] = parsed
                    break

    numeric_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    return time_col, numeric_cols


def summarize_numeric_table(df: pd.DataFrame, assume_currency: Optional[str]) -> Dict[str, Any]:
    res: Dict[str, Any] = {}
    desc = df.describe(include="all").to_dict()
    res["describe"] = desc

    # Top/bottom by sums (per column)
    col_sums = {c: float(df[c].dropna().sum()) for c in df.columns if pd.api.types.is_numeric_dtype(df[c])}
    res["top_columns_by_sum"] = sorted(col_sums.items(), key=lambda x: x[1], reverse=True)[:5]

    # Row totals if appropriate
    if len([c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]) >= 2:
        df["_row_total"] = df.select_dtypes(include=[np.number]).sum(axis=1)
        top_rows = df.sort_values("_row_total", ascending=False).head(5).drop(columns=["_row_total"])
        res["top_rows_by_total"] = top_rows.to_dict(orient="records")

    # Outliers per numeric column (z-score)
    outliers: Dict[str, List[Dict[str, Any]]] = {}
    for c in df.columns:
        if pd.api.types.is_numeric_dtype(df[c]):
            series = df[c].dropna().astype(float)
            if len(series) >= 8:
                z = np.abs(stats.zscore(series))
                mask = (z > 2.5)  # 2.5 std dev
                if mask.any():
                    inds = series.index[mask]
                    outliers[c] = [{"index": int(i), "value": float(series.loc[i]), "zscore": float(z[series.index.get_loc(i)])} for i in inds[:10]]
    if outliers:
        res["outliers"] = outliers

    # Time-series trends if time column present
    tcol, num_cols = detect_time_and_value_columns(df)
    if tcol and num_cols:
        try:
            ts = df[[tcol] + num_cols].dropna()
            ts = ts.sort_values(tcol)
            trends: Dict[str, Any] = {}
            for c in num_cols:
                if len(ts) < 4:
                    continue
                x = np.arange(len(ts))
                y = ts[c].astype(float).values
                slope, intercept, r, p, se = stats.linregress(x, y)
                trends[c] = {"slope_per_step": float(slope), "r": float(r), "p": float(p),
                             "start": float(y[0]), "end": float(y[-1])}
            if trends:
                res["trends"] = {"time_col": tcol, "metrics": trends}
        except Exception:
            pass

    res["assume_currency"] = assume_currency
    return res


def _maybe_to_number(v):
    if v is None:
        return v
    if isinstance(v, (int, float, np.integer, np.floating)):
        return v
    s = str(v).strip()
    if s == "":
        return np.nan
    # Remove common currency/formatting artifacts
    s = s.replace(",", "")
    s = s.replace("%", "")
    for sym in ["$", "₹", "€", "£"]:
        s = s.replace(sym, "")
    try:
        return float(s)
    except Exception:
        return v


# --- add to the bottom of app/analytics.py ---

import re

_NUMBER_PAT = re.compile(
    r"""
    (?:                                  # capture a value like:
      (?:USD|INR|EUR|GBP|\$|₹|€|£)\s?    # currency symbol/code
    )?
    (?:
      \d{1,3}(?:,\d{3})*                 # 1,234 style
      |\d+(?:\.\d+)?                     # 123 or 123.45
    )
    (?:\s?%|[KMB]|\s?(?:mn|bn))?         # % or K/M/B or mn/bn
    """,
    re.IGNORECASE | re.VERBOSE,
)

def extract_key_numbers_from_text(text: str, max_items: int = 20):
    """Return distinct numeric mentions with a short context sentence."""
    if not text:
        return []
    # Split into sentences (simple heuristic)
    sentences = re.split(r"(?<=[.!?])\s+\n?|\n{2,}", text)
    seen = set()
    results = []
    for s in sentences:
        for m in _NUMBER_PAT.finditer(s):
            val = m.group(0).strip()
            key = val.lower()
            if key in seen:
                continue
            seen.add(key)
            # Shorten sentence for context
            ctx = s.strip()
            if len(ctx) > 220:
                ctx = ctx[:217] + "..."
            results.append({"value": val, "context": ctx})
            if len(results) >= max_items:
                return results
    return results


def discover_headings(pages_text: list[str], max_headings: int = 15):
    """
    Simple heading discovery: lines that look like section headers (title case,
    ALL CAPS, numbered sections). Returns a ranked unique list.
    """
    cand = []
    for page in pages_text or []:
        for line in (page or "").splitlines():
            s = line.strip()
            if not s or len(s) < 3 or len(s) > 120:
                continue
            if re.match(r"^\d+(\.\d+)*\s+.+", s) or s.isupper() or s.istitle():
                # avoid table-ish artifacts
                if len(s.split()) <= 12 and not re.search(r"\d{2,}\s+\d{2,}", s):
                    cand.append(s)
    # Rank by frequency then length
    from collections import Counter
    ranked = sorted(
        Counter(cand).items(),
        key=lambda kv: (kv[1], len(kv[0])),
        reverse=True,
    )
    return [h for h, _ in ranked[:max_headings]]
