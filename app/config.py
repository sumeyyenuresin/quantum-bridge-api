from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration read from environment variables (or a .env file)."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="QBAPI_")

    database_url: str = "sqlite:///./qbridge_api.db"
    max_qubits: int = 12
    max_qasm_chars: int = 20_000
    max_shots: int = 100_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
