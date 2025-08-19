# # app/models.py
# from __future__ import annotations
# from typing import List, Optional, Literal
# from pydantic import BaseModel, Field


# class ReportTypeOut(BaseModel):
#     label: str = Field(description="Concise, lower-case noun phrase, e.g. 'weekly operations'")

# class TerminologyOut(BaseModel):
#     terms: List[str] = Field(default_factory=list, max_length=30)

# class KeyPoint(BaseModel):
#     bullet: str

# class KeyPointsOut(BaseModel):
#     key_points: List[KeyPoint]

# class InsightOut(BaseModel):
#     title: str
#     detail: str
#     severity: Literal["info", "low", "medium", "high", "critical"]
#     rationale: str
#     action: str

# class InsightsOut(BaseModel):
#     insights: List[InsightOut]

# class HighlightOut(BaseModel):
#     label: str
#     value: str
#     delta: Optional[str] = None
#     direction: Optional[Literal["up", "down", "flat"]] = None

# class HighlightsOut(BaseModel):
#     highlights: List[HighlightOut]

# # Executive summary (structured)
# class ExecSection(BaseModel):
#     name: str
#     points: List[str] = Field(default_factory=list, description="short bullets or sentences")

# class ExecutiveSummaryStructured(BaseModel):
#     style: Literal["executive", "analytic", "narrative", "bullet"]
#     report_type: str
#     language: str = "en"
#     sections: List[ExecSection]

# # Full package for insights generation prompt (optional)
# class AnalyticsPayload(BaseModel):
#     table_analytics: list
#     text_numbers: list
#     terminology: List[str]
#     report_type: Optional[str] = None
#     currency: Optional[str] = None
