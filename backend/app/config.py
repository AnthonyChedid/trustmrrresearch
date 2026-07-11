"""Application settings.

All secrets come exclusively from environment variables (or a local ``.env``
that is git-ignored). Secret values are typed as ``SecretStr`` so they are
masked in reprs, logs, and serialized output.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Make the repo's local configuration deterministic.

        This is a local-first application whose documented setup stores credentials in
        the repo-root ``.env``.  Prefer that file to inherited user/session variables so
        a stale machine-wide ``OPENAI_API_KEY`` cannot silently shadow the project key.
        Explicit constructor values remain highest priority, and deployments without an
        ``.env`` continue to use their runtime environment.
        """
        return (
            init_settings,
            dotenv_settings,
            env_settings,
            file_secret_settings,
        )

    database_url: str = Field(
        default="sqlite:///./data/trustmrr.sqlite3", alias="DATABASE_URL"
    )

    trustmrr_api_key: SecretStr | None = Field(default=None, alias="TRUSTMRR_API_KEY")
    trustmrr_base_url: str = Field(
        default="https://trustmrr.com/api/v1", alias="TRUSTMRR_BASE_URL"
    )
    trustmrr_requests_per_minute: int = Field(
        default=10, alias="TRUSTMRR_REQUESTS_PER_MINUTE"
    )

    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    tavily_api_key: SecretStr | None = Field(default=None, alias="TAVILY_API_KEY")
    serpapi_api_key: SecretStr | None = Field(default=None, alias="SERPAPI_API_KEY")

    llm_model: str = Field(default="gpt-4o", alias="LLM_MODEL")
    llm_max_companies_per_run: int = Field(default=20, alias="LLM_MAX_COMPANIES_PER_RUN")
    llm_max_tokens_per_company: int = Field(default=8000, alias="LLM_MAX_TOKENS_PER_COMPANY")
    llm_max_total_cost_usd: float = Field(default=10.0, alias="LLM_MAX_TOTAL_COST_USD")

    research_shortlist_size: int = Field(default=20, alias="RESEARCH_SHORTLIST_SIZE")
    request_timeout_seconds: float = Field(default=30.0, alias="REQUEST_TIMEOUT_SECONDS")
    raw_snapshot_directory: str = Field(default="./data/raw", alias="RAW_SNAPSHOT_DIRECTORY")
    report_directory: str = Field(default="./reports", alias="REPORT_DIRECTORY")
    scoring_config_path: str = Field(
        default=str(REPO_ROOT / "config" / "scoring.yaml"), alias="SCORING_CONFIG_PATH"
    )

    def resolve_path(self, value: str) -> Path:
        """Resolve a possibly-relative configured path against the repo root."""
        p = Path(value)
        return p if p.is_absolute() else (REPO_ROOT / p).resolve()

    @property
    def raw_snapshot_dir(self) -> Path:
        return self.resolve_path(self.raw_snapshot_directory)

    @property
    def report_dir(self) -> Path:
        return self.resolve_path(self.report_directory)

    @property
    def resolved_database_url(self) -> str:
        """Anchor relative SQLite paths at the repo root so CLI/server agree."""
        url = self.database_url
        prefix = "sqlite:///"
        if url.startswith(prefix) and not url.startswith("sqlite:////"):
            rel = url.removeprefix(prefix)
            if rel.startswith("./") or not Path(rel).is_absolute():
                resolved = (REPO_ROOT / rel).resolve()
                resolved.parent.mkdir(parents=True, exist_ok=True)
                return f"sqlite:///{resolved.as_posix()}"
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
