"""Integracao (bonus - Parte 2) com Google Drive e Google Sheets via OAuth 2.0.

Fluxo suportado:
  1. Salva o JSON de uma QueryResult no Google Drive, nomeado como
     "{IDENTIFICADOR_UNICO}_{DATA_HORA}.json" (conforme exigido no desafio).
  2. Registra uma linha no Google Sheets com: identificador unico, nome, cpf,
     data/hora da consulta e o link direto do arquivo no Drive.

Este modulo so e exercitado quando credenciais OAuth validas estao
disponiveis (`GOOGLE_OAUTH_CLIENT_SECRET_FILE`). Sem elas, `is_configured()`
retorna False e o chamador deve pular a integracao de forma explicita -
nunca inventamos um link de Drive falso.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config.settings import Settings
from app.exceptions import RoboError
from app.models.domain import QueryResult

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/spreadsheets",
]


class GoogleIntegrationError(RoboError):
    """Falha ao autenticar ou interagir com as APIs do Google Drive/Sheets."""


@dataclass(frozen=True)
class DriveUploadResult:
    file_id: str
    file_name: str
    web_view_link: str


def is_configured(settings: Settings) -> bool:
    """True se o arquivo de credenciais OAuth (client secret) existir no disco."""
    return settings.resolved_google_oauth_client_secret_file().exists()


def _get_credentials(settings: Settings):  # -> google.oauth2.credentials.Credentials
    """Carrega/renova (ou solicita, via fluxo local) as credenciais OAuth do usuario.

    O token e persistido em `GOOGLE_OAUTH_TOKEN_FILE` apos o primeiro consentimento,
    para que execucoes seguintes nao exijam interacao manual novamente.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token_file = settings.resolved_google_oauth_token_file()
    client_secret_file = settings.resolved_google_oauth_client_secret_file()
    creds: Credentials | None = None

    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not client_secret_file.exists():
                raise GoogleIntegrationError(
                    f"Client secret OAuth nao encontrado em {client_secret_file}",
                    user_message=(
                        "Integracao com Google nao configurada: client_secret.json ausente."
                    ),
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_file), SCOPES)
            creds = flow.run_local_server(port=0)

        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    return creds


def upload_json_to_drive(
    result: QueryResult, *, settings: Settings, identifier: str
) -> DriveUploadResult:
    """Salva o JSON da consulta no Google Drive: `{identifier}_{DATA_HORA}.json`."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaInMemoryUpload

    creds = _get_credentials(settings)
    service = build("drive", "v3", credentials=creds)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_name = f"{identifier}_{timestamp}.json"
    payload_json = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2)
    payload = payload_json.encode("utf-8")

    metadata: dict[str, Any] = {"name": file_name, "mimeType": "application/json"}
    if settings.google_drive_folder_id:
        metadata["parents"] = [settings.google_drive_folder_id]

    media = MediaInMemoryUpload(payload, mimetype="application/json", resumable=False)
    try:
        created = (
            service.files()
            .create(body=metadata, media_body=media, fields="id, webViewLink")
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        raise GoogleIntegrationError(f"Falha ao enviar JSON ao Google Drive: {exc}") from exc

    return DriveUploadResult(
        file_id=created["id"], file_name=file_name, web_view_link=created.get("webViewLink", "")
    )


def append_row_to_sheet(
    result: QueryResult,
    *,
    settings: Settings,
    identifier: str,
    drive_link: str,
) -> None:
    """Registra uma linha no Google Sheets com os metadados da consulta e o link do Drive."""
    from googleapiclient.discovery import build

    if not settings.google_sheets_spreadsheet_id:
        raise GoogleIntegrationError(
            "GOOGLE_SHEETS_SPREADSHEET_ID nao configurado.",
            user_message="Integracao com Google Sheets nao configurada.",
        )

    creds = _get_credentials(settings)
    service = build("sheets", "v4", credentials=creds)

    row = [
        identifier,
        result.person.nome if result.person else "",
        result.query.search_value if result.query.search_type == "cpf" else "",
        result.query.finished_at.isoformat() if result.query.finished_at else "",
        drive_link,
    ]

    try:
        service.spreadsheets().values().append(
            spreadsheetId=settings.google_sheets_spreadsheet_id,
            range=f"{settings.google_sheets_worksheet_name}!A:E",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()
    except Exception as exc:  # noqa: BLE001
        raise GoogleIntegrationError(f"Falha ao registrar linha no Google Sheets: {exc}") from exc


def export_result_to_json_file(result: QueryResult, *, directory: Path, identifier: str) -> Path:
    """Fallback local (sem Google): grava o JSON em disco com o padrao de nome exigido."""
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = directory / f"{identifier}_{timestamp}.json"
    file_path.write_text(
        json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("JSON exportado localmente em %s (Google Drive nao configurado)", file_path)
    return file_path
