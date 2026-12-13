"""Project settings, read once from backend/.env (and the environment)."""
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    # OpenAI (through LangChain)
    openai_api_key: SecretStr | None = None
    # One model for every generation step. OPENAI_DEFAULT_MODEL is accepted for older .env files.
    openai_model: str = Field("gpt-6-luna", validation_alias=AliasChoices("openai_model", "openai_default_model"))
    openai_embedding_model: str = "text-embedding-3-small"

    # Azure OpenAI: used instead of OpenAI when endpoint + key are set
    azure_openai_endpoint: str = ""
    azure_openai_api_key: SecretStr | None = None
    azure_openai_api_version: str = ""
    azure_openai_chat_deployment: str = "gpt-6-luna"
    azure_openai_embedding_deployment: str = "text-embedding-3-small"

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: SecretStr | None = None
    neo4j_database: str = "neo4j"

    # Workflow
    max_agent_retries: int = 2
    ownership_max_depth: int = 3
    data_snapshot_date: str = "2026-12-11"

    # Web
    app_env: str = "development"                     # "production" hides /docs
    frontend_origins: str = "http://localhost:5173"  # comma-separated origins allowed by CORS
    cookie_secure: bool = False                      # true once the site is served over HTTPS
    trust_proxy: bool = False                        # true only behind nginx that sets X-Real-IP

    # Paths
    data_dir: Path = PROJECT_ROOT / "data"
    storage_dir: Path = BACKEND_DIR / "storage"
    prompts_dir: Path = BACKEND_DIR / "prompts"
    config_dir: Path = BACKEND_DIR / "config"


@lru_cache
def get_settings() -> Settings:
    return Settings()
