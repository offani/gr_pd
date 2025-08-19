


from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Server
    APP_NAME: str = "PDF Insights API"
    ENV: str = Field(default="production", description="environment name")
    API_V1_PREFIX: str = "/api/v1"

    # LLM
    OPENAI_API_KEY: str | None = "your env"
    OPENAI_MODEL: str = "gemini-2.0-flash"  # fast, low-latency, good reasoning
    OPENAI_TIMEOUT_S: int = 60

    # Limits
    MAX_PDF_MB: int = 25
    MAX_PAGES: int = 200
    MAX_TABLE_ROWS: int = 200000  # guardrail

    # Analysis
    SUMMARY_TARGET_TOKENS: int = 500  # concise executive brief
    INSIGHTS_TARGET_TOKENS: int = 600
    TERMINOLOGY_TARGET_TOKENS: int = 400

    class Config:
        env_file = ".env"


settings = Settings()
