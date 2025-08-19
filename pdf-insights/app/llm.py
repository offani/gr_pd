

from typing import Iterable
from langchain_google_genai.chat_models import ChatGoogleGenerativeAI

from app.config import settings


def get_llm():
    if not settings.OPENAI_API_KEY:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Provide it via environment variable."
        )
    # Small, fast, reasonably smart; swap with larger for more depth.
    return ChatGoogleGenerativeAI(
        api_key=settings.OPENAI_API_KEY,
        model=settings.OPENAI_MODEL,
        temperature=0.2,
        timeout=settings.OPENAI_TIMEOUT_S,
    )



def get_structured_llm(pydantic_schema):
    """
    Returns an LLM bound to output the given Pydantic schema using tool-calling / JSON mode.
    """
    return get_llm().with_structured_output(pydantic_schema)

def count_tokens_estimate(chunks: Iterable[str]) -> int:
    # Simple estimate; we keep summaries tight anyway.
    return sum(max(1, len(c) // 4) for c in chunks)
