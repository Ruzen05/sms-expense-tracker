"""Typed application configuration loaded from `.env` and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

LLMProvider = Literal["auto", "ollama", "gemini", "openai", "rules"]
VALID_LLM_PROVIDERS: frozenset[str] = frozenset({"auto", "ollama", "gemini", "openai", "rules"})


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Runtime settings for database, charts, LLM categorization, and web server."""

    database_path: Path = Path("data/expenses.db")
    default_currency: str = "INR"
    charts_dir: Path = Path("data/charts")
    llm_provider: LLMProvider = "auto"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.0-flash"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    web_host: str = "127.0.0.1"
    web_port: int = 8080

    @classmethod
    def from_env(cls, env_file: Path | str | None = ".env") -> AppConfig:
        """Load configuration from an optional `.env` file and process environment."""
        if env_file is not None:
            env_path = Path(env_file)
            if env_path.is_file():
                load_dotenv(dotenv_path=env_path, override=False)
        else:
            load_dotenv(override=False)

        raw_provider = os.getenv("LLM_PROVIDER", "auto").strip().lower()
        if raw_provider not in VALID_LLM_PROVIDERS:
            valid_list = ", ".join(sorted(VALID_LLM_PROVIDERS))
            raise ValueError(
                f"Invalid LLM_PROVIDER '{raw_provider}'. Expected one of: {valid_list}"
            )

        raw_port = os.getenv("WEB_PORT", "8080").strip()
        try:
            web_port = int(raw_port)
        except ValueError as exc:
            raise ValueError(f"Invalid WEB_PORT '{raw_port}': must be an integer") from exc
        if not (1 <= web_port <= 65535):
            raise ValueError(f"Invalid WEB_PORT '{web_port}': must be between 1 and 65535")

        default_currency = os.getenv("DEFAULT_CURRENCY", "INR").strip().upper() or "INR"
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or None
        openai_key = os.getenv("OPENAI_API_KEY", "").strip() or None

        return cls(
            database_path=Path(os.getenv("DATABASE_PATH", "data/expenses.db").strip()),
            default_currency=default_currency,
            charts_dir=Path(os.getenv("CHARTS_DIR", "data/charts").strip()),
            llm_provider=raw_provider,  # type: ignore[arg-type]
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
            .strip()
            .rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2").strip(),
            gemini_api_key=gemini_key,
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip(),
            openai_api_key=openai_key,
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
            .strip()
            .rstrip("/"),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
            web_host=os.getenv("WEB_HOST", "127.0.0.1").strip() or "127.0.0.1",
            web_port=web_port,
        )


def load_config(env_file: Path | str | None = ".env") -> AppConfig:
    """Convenience wrapper to load `AppConfig`."""
    return AppConfig.from_env(env_file=env_file)
