"""Configuracao centralizada da aplicacao, carregada a partir de variaveis de ambiente/.env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Configuracoes tipadas da aplicacao. Ver .env.example para a lista completa."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Portal da Transparencia / navegador
    portal_base_url: str = "https://portaldatransparencia.gov.br"
    browser_headless: bool = True
    browser_engine: str = "chromium"
    browser_navigation_timeout_ms: int = 30_000
    browser_action_timeout_ms: int = 15_000
    max_concurrent_queries: int = 3

    # Retries
    retry_max_attempts: int = 3
    retry_backoff_seconds: float = 2.0

    # Evidencias e logs
    evidence_dir: Path = Path("evidence")
    log_level: str = "INFO"
    log_dir: Path = Path("logs")

    # API
    api_title: str = "Robo Portal da Transparencia API"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_key: str = ""

    # Google (bonus)
    google_oauth_client_secret_file: Path = Path("credentials/client_secret.json")
    google_oauth_token_file: Path = Path("credentials/token.json")
    google_drive_folder_id: str = ""
    google_sheets_spreadsheet_id: str = ""
    google_sheets_worksheet_name: str = "Consultas"

    # Automation platform (bonus)
    automation_webhook_url: str = ""
    public_api_base_url: str = "http://localhost:8000"

    def resolved_evidence_dir(self) -> Path:
        path = (
            self.evidence_dir
            if self.evidence_dir.is_absolute()
            else PROJECT_ROOT / self.evidence_dir
        )
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolved_log_dir(self) -> Path:
        path = self.log_dir if self.log_dir.is_absolute() else PROJECT_ROOT / self.log_dir
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolved_google_oauth_client_secret_file(self) -> Path:
        path = self.google_oauth_client_secret_file
        return path if path.is_absolute() else PROJECT_ROOT / path

    def resolved_google_oauth_token_file(self) -> Path:
        path = self.google_oauth_token_file
        return path if path.is_absolute() else PROJECT_ROOT / path


@lru_cache
def get_settings() -> Settings:
    """Retorna a instancia (cacheada) de configuracoes da aplicacao."""
    return Settings()
