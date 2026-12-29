from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    anthropic_api_key: str = ""
    typesafe_api_key: str = ""
    tailor_model: str = "claude-opus-5-6"
    tailor_effort: str = "low"
    jev_model: str = "jev-latest"
    jev_url: str = "https://api.typesafe.ai/v1/systemone"
    pdf_browser_channel: str = "chrome"
    data_dir: Path = ROOT / "data"
    prompt_file: Path = ROOT / "prompts" / "tailoring.md"


class ServiceError(Exception):
    """A failure with a message that is safe to show to the user."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status
