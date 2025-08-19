# app/graph.py
from __future__ import annotations
from typing import TypedDict, List, Dict, Any, Optional
import json
import re
from langgraph.graph import StateGraph, END
from langchain.schema import HumanMessage, SystemMessage
from app.llm import get_llm
from app.analytics import (
    normalize_tables,
    summarize_numeric_table,
    extract_key_numbers_from_text,
    discover_headings,
)
from app.config import settings


class GraphState(TypedDict, total=False):
    # Inputs
    text: str
    pages_text: List[str]
    tables: List[Dict[str, Any]]  # JSONable tables: {"columns":[...],"rows":[...]}
    assume_currency: Optional[str]
    organization: Optional[str]

    # User steering
    report_type: Optional[str]
    user_prompt: Optional[str]
    output_style: Optional[str]
    sections: Optional[List[str]]
    language: Optional[str]

    # Derived
    inferred_report_type: Optional[str]
    terminology: List[str]

    # Markdown outputs
    executive_summary: str
    key_points_md: str
    insights_md: str
    highlights_md: str

    meta: Dict[str, Any]


def _jsonify_cell(x):
    try:
        if hasattr(x, "item"):
            return x.item()
    except Exception:
        pass
    if x != x:
        return None
    return x


def _tables_to_jsonable(tables):
    out = []
    for df in tables:
        out.append({
            "columns": list(map(str, df.columns)),
            "rows": [list(map(_jsonify_cell, r)) for _, r in df.iterrows()],
        })
    return out

# ---------- add these small helpers (top-level in graph.py) ----------

_JSON_ARRAY_RE = re.compile(r"\[[\s\S]*\]")

def _try_parse_json_array(s: str) -> List[str]:
    """
    Best-effort: extract the first JSON array-looking region (even if inside code fences),
    then json.loads it. Returns [] on failure.
    """
    if not s:
        return []
    # strip code fences if present
    s2 = s.strip()
    if s2.startswith("```"):
        # remove the first fence and anything like ```json
        s2 = re.sub(r"^```(?:json|javascript|js|txt|md)?\s*", "", s2, flags=re.IGNORECASE)
        # remove trailing ```
        s2 = re.sub(r"\s*```$", "", s2)

    # find the first [...] block
    m = _JSON_ARRAY_RE.search(s2)
    if m:
        cand = m.group(0)
        try:
            arr = json.loads(cand)
            if isinstance(arr, list):
                # keep short strings only
                return [str(x).strip()[:200] for x in arr if isinstance(x, (str, int, float))]
        except Exception:
            pass
    # try direct parse as last resort
    try:
        arr = json.loads(s2)
        if isinstance(arr, list):
            return [str(x).strip()[:200] for x in arr if isinstance(x, (str, int, float))]
    except Exception:
        pass
    return []


_MD_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+)$")

def _try_parse_markdown_bullets(s: str) -> List[str]:
    """
    If LLM returned a markdown list, capture items.
    """
    items: List[str] = []
    for line in (s or "").splitlines():
        m = _MD_BULLET_RE.match(line)
        if m:
            item = m.group(1).strip().strip("-•").strip()
            if item:
                items.append(item[:200])
    return items


_STOPWORDS = {
    "and","or","of","the","a","an","in","on","for","to","by","as","at","is","are","be","with",
    "total","note","amount","balance","balances","table","page","year","quarter","month","week"
}

_ACRONYM_RE = re.compile(r"\b[A-Z]{2,6}\b")
_TERM_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-\&/]*")

def _heuristic_terms(text: str, headings: List[str], table_headers: List[str], limit: int = 30) -> List[str]:
    """
    Heuristic fallback: gather candidate tokens from headings + headers + text acronyms,
    filter stopwords, dedupe, and return top-N by first-seen order.
    """
    candidates: List[str] = []

    # Headings and headers (split into tokens)
    for src in (headings or []) + (table_headers or []):
        for tok in _TERM_TOKEN_RE.findall(src or ""):
            t = tok.strip().strip("-/&").lower()
            if not t or t in _STOPWORDS or len(t) < 2:
                continue
            candidates.append(t)

    # Acronyms from body text (keep uppercase form)
    for m in _ACRONYM_RE.finditer(text or ""):
        ac = m.group(0).strip()
        if ac and ac.lower() not in _STOPWORDS:
            candidates.append(ac)

    # Deduplicate while preserving order
    seen = set()
    out: List[str] = []
    for x in candidates:
        if x not in seen:
            seen.add(x)
            out.append(x)
        if len(out) >= limit:
            break
    return out




def node_classify_report_type(state: GraphState) -> GraphState:
    """Use user-provided report_type if present; otherwise, infer a concise label."""
    if state.get("report_type"):
        return {"inferred_report_type": state["report_type"]}

    llm = get_llm()
    sample = (state.get("text") or "")[:10000]
    heads = discover_headings(state.get("pages_text", []))
    headers = []
    for t in state.get("tables", []):
        headers.extend(t.get("columns", []))

    prompt = f"""
Infer a concise business report type label (lower-case noun phrase) from the text sample,
discovered headings, and table headers. Examples: 'sales report', 'alerts', 'weekly operations',
'daily production', 'finance performance', 'board update', 'market analysis', 'compliance'.

TEXT SAMPLE (truncated):
{sample}

HEADINGS:
{heads}

TABLE HEADERS:
{headers}

Output ONLY the label, no extra text.
"""
    msg = llm.invoke([HumanMessage(content=prompt)])
    label = (msg.content or "").strip().strip(".").lower()
    return {"inferred_report_type": label or "business report"}


# ---------- replace your existing node_understand_context with this ----------

def node_understand_context(state: GraphState) -> GraphState:
    """
    Extract domain terms as a Python list with robust fallbacks:
    1) Parse LLM JSON array (even if inside code fences)
    2) Parse Markdown bullets
    3) Heuristic extraction from headings + table headers + acronyms
    """
    llm = get_llm()
    sample = (state.get("text") or "")[:12000]

    headers: List[str] = []
    for t in state.get("tables", []) or []:
        try:
            headers.extend([str(c) for c in (t.get("columns") or [])])
        except Exception:
            continue

    headings = discover_headings(state.get("pages_text", []))

    prompt = f"""
You are a senior business analyst.

Return ONLY a JSON array (max 30) of short domain terms/phrases/KPIs present or implied in this document.
Each item must be brief (e.g., "COGS", "EBITDA", "On-time delivery", "Deferred revenue", "Churn", "Utilization").

TEXT (truncated):
{sample}

TABLE HEADERS:
{headers}

HEADINGS:
{headings}

Rules:
- Output a JSON array only, no prose, no markdown, no code fences.
- Do not repeat items; keep them concise.
"""
    msg = llm.invoke([HumanMessage(content=prompt)])
    raw = (msg.content or "").strip()

    # 1) Try robust JSON array parsing
    terms = _try_parse_json_array(raw)

    # 2) If empty, try markdown bullet parsing
    if not terms:
        terms = _try_parse_markdown_bullets(raw)

    # 3) If still empty, heuristic fallback
    if not terms:
        terms = _heuristic_terms(sample, headings, headers)

    # Final clean-up: title‑case multiword, keep acronyms as-is, dedupe, cap to 30
    cleaned: List[str] = []
    seen = set()
    for t in terms:
        s = str(t).strip()
        if not s:
            continue
        # if it looks like an acronym, keep casing; else title-case light
        if _ACRONYM_RE.fullmatch(s):
            norm = s
        else:
            norm = " ".join(w.capitalize() if len(w) > 2 else w.lower() for w in s.split())
        if norm not in seen:
            seen.add(norm)
            cleaned.append(norm)
        if len(cleaned) >= 30:
            break

    return {"terminology": cleaned}

def node_generate_key_points(state: GraphState) -> GraphState:
    """Produce Markdown bullets for executive key points."""
    llm = get_llm()
    nums = extract_key_numbers_from_text(state.get("text") or "")
    heads = discover_headings(state.get("pages_text", []))
    lang = state.get("language") or "en"

    prompt = f"""
Create 4–8 executive key points as a Markdown bullet list.
Each bullet one concise line, decision-focused. Language: {lang}.
Use the key numbers and heading priorities; avoid duplication.

Key numbers (JSON):
{json.dumps(nums)[:8000]}

Headings:
{heads}

Output ONLY Markdown bullets, no intro or outro.
"""
    msg = llm.invoke([HumanMessage(content=prompt)])
    return {"key_points_md": (msg.content or "").strip()}


def node_generate_summary(state: GraphState) -> GraphState:
    """Produce a Markdown executive summary honoring style/sections/user_prompt."""
    llm = get_llm()
    text = state.get("text") or ""
    org = state.get("organization") or "the organization"
    terminology = state.get("terminology", [])
    report_type = state.get("inferred_report_type") or state.get("report_type") or "business report"
    user_prompt = state.get("user_prompt") or ""
    style = state.get("output_style") or "executive"
    language = state.get("language") or "en"
    sections = state.get("sections") or ["KPIs", "Risks", "Opportunities", "Trends", "Actions"]

    prompt = f"""
Act as Chief of Staff. Write a concise, leadership-ready **Markdown** executive summary
for a {report_type} at {org}. Style: {style}. Language: {language}.
If sections are provided, organize using `##` headings for those sections.
Use bullets where appropriate; keep it tight and decision-focused (~{settings.SUMMARY_TARGET_TOKENS} tokens).
Respect any user instructions.

User instructions:
{user_prompt}

Business terminology:
{terminology}

Sections to include:
{sections}

Source text (truncated):
{text[:18000]}

Output ONLY the Markdown summary (no extra commentary).
"""
    msg = llm.invoke([HumanMessage(content=prompt)])
    return {"executive_summary": (msg.content or "").strip()}


def node_generate_insights(state: GraphState) -> GraphState:
    """
    Convert analytics + text numbers into Insights (Markdown table or bullets)
    and Highlights (Markdown bullets or compact table).
    """
    import pandas as pd
    assume_currency = state.get("assume_currency")
    json_tables = state.get("tables", []) or []
    dfs = [pd.DataFrame(t["rows"], columns=t["columns"]) for t in json_tables]
    analytics_blocks = [summarize_numeric_table(df, assume_currency) for df in dfs]

    text_numbers = extract_key_numbers_from_text(state.get("text") or "")

    payload = {
        "table_analytics": analytics_blocks,
        "text_numbers": text_numbers,
        "terminology": state.get("terminology", []),
        "report_type": state.get("inferred_report_type") or state.get("report_type"),
        "currency": assume_currency,
    }

    llm = get_llm()
    prompt_i = f"""
From the analytics payload, produce prioritized insights as Markdown.
Prefer a compact table with columns:
| Title | Severity | Detail | Rationale | Action |

Rules:
- Severity must be one of: info, low, medium, high, critical
- Keep rows concise (1–2 lines each).
- If a table is not suitable (e.g., no numeric signals), output a Markdown bullet list.

Analytics payload (JSON):
{json.dumps(payload)[:28000]}

Output ONLY Markdown (table or bullets). No extra text.
"""
    insights_md = llm.invoke([HumanMessage(content=prompt_i)]).content or ""
    insights_md = insights_md.strip()

    prompt_h = f"""
Produce 3–7 succinct highlights (top-of-page callouts) from the same payload.
Return Markdown: either a bullet list or a compact table with columns:
| Label | Value | Delta | Direction |

Direction values: up, down, flat. Omit Delta/Direction if not applicable.

Analytics payload (JSON):
{json.dumps(payload)[:12000]}

Output ONLY Markdown. No preface or suffix.
"""
    highlights_md = llm.invoke([HumanMessage(content=prompt_h)]).content or ""
    highlights_md = highlights_md.strip()

    return {"insights_md": insights_md, "highlights_md": highlights_md}


def build_graph():
    graph = StateGraph(GraphState)

    graph.add_node("classify_report_type", node_classify_report_type)
    graph.add_node("understand_context", node_understand_context)
    graph.add_node("generate_key_points", node_generate_key_points)
    graph.add_node("generate_summary", node_generate_summary)
    graph.add_node("generate_insights", node_generate_insights)

    graph.set_entry_point("classify_report_type")
    graph.add_edge("classify_report_type", "understand_context")
    graph.add_edge("understand_context", "generate_key_points")
    graph.add_edge("generate_key_points", "generate_summary")
    graph.add_edge("generate_summary", "generate_insights")
    graph.add_edge("generate_insights", END)

    return graph.compile()
