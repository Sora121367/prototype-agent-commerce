from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env", extra="ignore"
    )

    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen3:1.7b"
    ollama_num_ctx: int = 8192
    ollama_temperature: float = 0.3
    # Kept as str: list[str] would make pydantic-settings JSON-parse the env value.
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
