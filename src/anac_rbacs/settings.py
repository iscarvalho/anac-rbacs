"""Runtime configuration, read from environment variables and an optional .env file."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ANAC_", extra="ignore")

    database_url: str = "postgresql://anac:anac@localhost:5433/anac_rbacs"
    voyage_api_key: SecretStr | None = Field(default=None, validation_alias="VOYAGE_API_KEY")
    embedding_model: str = "voyage-4"
    embedding_dimensions: int = 1024  # must match vector(1024) in 003_embeddings.sql

    # HTTP transport. 127.0.0.1 accepts local connections only; a container sets 0.0.0.0.
    host: str = "127.0.0.1"
    port: int = 8000
    max_connections: int = 4  # database connections the server may hold at once
    # Required when serving HTTP beyond this machine; see auth.required_token.
    api_token: SecretStr | None = None
