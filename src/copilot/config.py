"""App settings, read from environment variables (or a local .env file)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Bureaucracy Copilot"
    # Example: postgresql://copilot:copilot@localhost:5432/copilot
    database_url: str | None = None
    # Free key from https://console.groq.com/keys - never commit it; it lives in .env only.
    groq_api_key: str | None = None
    # Models come and go; list the current ones with:  uv run python -m copilot.models
    groq_model: str = "openai/gpt-oss-120b"
    # Translating a question is easy, so a small fast model will do. It has its own daily
    # budget, separate from the answer model's. Must exist: check `copilot.models`.
    translate_model: str = "openai/gpt-oss-20b"
    # Websites allowed to call the API from a browser (CORS): the local dev server and the
    # GitHub Pages site. Override with CORS_ORIGINS='["https://..."]' in .env if they change.
    cors_origins: list[str] = ["http://localhost:3000", "https://k3lly-k3lly.github.io"]
    # Questions per visitor (IP address). Groq's free tier gives ~100 questions a day in
    # total, so one visitor must not be able to use them all up.
    ask_per_minute: int = 5
    ask_per_day: int = 30
    feedback_per_minute: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
