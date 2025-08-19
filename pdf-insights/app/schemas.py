# app/schemas.py
from __future__ import annotations

from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Healthcheck response."""
    status: str = "ok"


class SummarizeRequest(BaseModel):
    """
    Request knobs to steer parsing and summarization behavior.
    All fields are optional; sensible defaults apply.
    """
    # User steering
    report_type: Optional[str] = Field(
        default=None,
        description="User-provided doc type (e.g., 'sales', 'alerts', 'weekly report'). "
                    "If omitted, the service will infer it.",
    )
    user_prompt: Optional[str] = Field(
        default=None,
        description="Freeform instructions to tailor output "
                    "(e.g., 'Focus on APAC supply delays').",
    )
    output_style: Literal["executive", "analytic", "narrative", "bullet"] = Field(
        default="executive",
        description="Controls tone and structure of the summary.",
    )
    sections: Optional[List[str]] = Field(
        default=None,
        description="Requested sections for the summary, "
                    "e.g., ['KPIs','Risks','Opportunities','Actions'].",
    )
    language: Optional[str] = Field(
        default="en",
        description="Target language for outputs (ISO code), e.g., 'en', 'hi'.",
    )

    # Page selection
    pages: Optional[List[int]] = Field(
        default=None,
        description="0-indexed page list filter (e.g., pages=0&pages=1). "
                    "If None, process all pages.",
    )

    # Context hints
    assume_currency: Optional[str] = Field(
        default=None,
        description="ISO currency code hint (e.g., USD, EUR, INR) "
                    "to improve numeric interpretations.",
    )
    organization: Optional[str] = Field(
        default=None,
        description="Organization name to personalize summaries.",
    )


class SummarizeResponse(BaseModel):
    """
    Structured result of the PDF analysis and summarization.

    All human-readable sections are returned as **Markdown strings** so they can be
    rendered directly in clients. Each section should be well-formed Markdown,
    using headings, bullet lists, and tables (when appropriate).
    """
    executive_summary: str = Field(
        description="**Markdown**: concise, leadership-ready summary. "
                    "Use headings and/or bullet lists."
    )

    key_points_md: str = Field(
        default="",
        description="**Markdown**: 4–8 one-line bullets capturing "
                    "the essence of the document.",
    )

    business_terminology_md: str = Field(
        default="",
        description="**Markdown**: bulleted list of detected domain terms, "
                    "KPIs, and phrases from the document.",
    )

    insights_md: str = Field(
        default="",
        description="**Markdown**: prioritized, actionable insights with severity "
                    "and next steps. Prefer a bulleted list or a Markdown table "
                    "with columns like `Title | Severity | Detail | Rationale | Action`.",
    )

    highlights_md: str = Field(
        default="",
        description="**Markdown**: short metric/value callouts suitable for "
                    "top-of-page badges. Use a bulleted list or compact table.",
    )

    inferred_report_type: Optional[str] = Field(
        default=None,
        description="Inferred report type label if not provided by the user "
                    "(e.g., 'weekly operations').",
    )

    meta: dict = Field(
        default_factory=dict,
        description="Extraction and processing metadata (pages, tables, "
                    "file name, etc.).",
    )
