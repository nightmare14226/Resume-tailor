from __future__ import annotations

from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
MIN_PASSWORD = 12


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,  # The input holds the keys, and errors go to the log.
    )

    anthropic_api_key: str = ""
    typesafe_api_key: str = ""
    tailor_model: str = "claude-opus-5-6"
    tailor_effort: str = "low"
    score_model: str = "claude-haiku-5-5"
    """Rates how well the candidate's work fits the role."""
    jev_model: str = "jev-latest"
    jev_url: str = "https://api.typesafe.ai/v1/systemone"
    pdf_browser_channel: str = "chrome"
    app_host: str = "127.0.0.1"
    port: int = 8100
    app_password: str = ""
    """Asked for on every page when set. Required once the app answers other computers."""
    database_url: str = ""
    """Postgres for the history, such as Supabase. Without it, the history is a file."""
    data_dir: Path = ROOT / "data"
    prompt_file: Path = ROOT / "prompts" / "tailoring.md"

    @property
    def is_online(self) -> bool:
        return self.app_host not in ("127.0.0.1", "localhost")

    @model_validator(mode="after")
    def _needs_password_online(self) -> Settings:
        if self.is_online and len(self.app_password) < MIN_PASSWORD:
            found = len(self.app_password)
            now = f"It has {found}." if found else "It is empty or not set."
            raise ValueError(
                f"Set APP_PASSWORD to at least {MIN_PASSWORD} characters. {now} "
                "Without it, anyone who finds the address can read every resume."
            )
        return self


class ServiceError(Exception):
    """A failure with a message that is safe to show to the user."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status
