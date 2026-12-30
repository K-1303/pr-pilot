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
    poll_seconds: int = 60
    summary_time: str = "09:00"
    timezone: str = "UTC"
    max_steps: int = 20

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def repositories(self) -> list[str]:
        return [item.strip() for item in self.repos.split(",") if item.strip()]
