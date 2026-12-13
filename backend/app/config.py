from functools import lru_cache
from pathlib import Path

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql://wiki:wiki@localhost:5433/llmwiki"

    anthropic_api_key: str = ""
    wiki_model: str = "claude-opus-5-5"
    wiki_effort: str = "medium"

    embed_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embed_dim: int = 384

    ca_bundle: str = ""
    verify_ssl: bool = True

    confluence_url: str = ""
    confluence_pat: str = ""
    jira_url: str = ""
    jira_pat: str = ""
    servicenow_url: str = ""
    servicenow_user: str = ""
    servicenow_password: str = ""

    # Directory of the built UI; empty = <repo>/frontend/dist
    static_dir: str = ""

    @property
    def static_path(self) -> Path:
        return Path(self.static_dir) if self.static_dir else ROOT / "frontend" / "dist"

    @property
    def ssl_verify(self) -> bool | str:
        if not self.verify_ssl:
            return False
        return self.ca_bundle or True


@lru_cache
def settings() -> Settings:
    return Settings()


@lru_cache
def sources_config() -> dict:
    path = ROOT / "config" / "sources.yaml"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Create it: cp config/sources.example.yaml config/sources.yaml"
        )
    return yaml.safe_load(path.read_text()) or {}
