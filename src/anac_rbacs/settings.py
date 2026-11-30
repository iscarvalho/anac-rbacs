"""Runtime configuration, read from environment variables and an optional .env file."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ANAC_", extra="ignore")

    database_url: str = "postgresql://anac:anac@localhost:5433/anac_rbacs"
    voyage_api_key: SecretStr | None = Field(default=None, validation_alias="VOYAGE_API_KEY")
    embedding_model: str = "voyage-4"
    embedding_dimensions: int = 1024  # must match vector(1024) in 003_embeddings.sql
