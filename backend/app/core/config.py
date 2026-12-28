from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOXLEDGER_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
    )

    app_name: str = "VoxLedger"
    catalogue_path: Path = PROJECT_ROOT / "backend/app/data/mock_catalogue.json"
    llm_provider: str | None = None
    llm_interval_seconds: float = Field(default=3.5, ge=0, le=22)
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    input_per_million: float | None = None
    output_per_million: float | None = None

    @field_validator("catalogue_path")
    @classmethod
    def resolve_catalogue_path(cls, value: Path) -> Path:
        return value if value.is_absolute() else PROJECT_ROOT / value
