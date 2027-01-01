from decimal import Decimal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseConfig(BaseSettings):
    database_url: str

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class Config(BaseSettings):
    database_url: str
    github_token: str
    repos: str
    telegram_token: str
    telegram_chat_id: int
    model: str = "google_genai:gemini-3.6-flash"
    model_api_key: str | None = None
    poll_seconds: int = 60
    summary_time: str = "09:00"
    timezone: str = "UTC"
    max_steps: int = Field(default=20, gt=0)
    max_diff_chars: int = Field(default=30000, gt=0)
    monthly_model_budget_usd: Decimal = Field(default=Decimal("20.00"), gt=0)
    model_input_cost_per_million_usd: Decimal = Field(default=Decimal("1.00"), ge=0)
    model_output_cost_per_million_usd: Decimal = Field(default=Decimal("5.00"), ge=0)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    @field_validator("model")
    @classmethod
    def supported_model(cls, value: str) -> str:
        provider, separator, model_name = value.partition(":")
        if not separator or provider not in {"google_genai", "openai", "anthropic"} or not model_name:
            raise ValueError("MODEL must use google_genai:model, openai:model, or anthropic:model")
        return value

    @property
    def repositories(self) -> list[str]:
        return [item.strip() for item in self.repos.split(",") if item.strip()]
