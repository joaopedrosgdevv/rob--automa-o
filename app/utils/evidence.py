"""Captura de screenshot e conversao para Base64 (evidencia da consulta)."""

from __future__ import annotations

import asyncio
import base64
import binascii
from datetime import UTC, datetime
from pathlib import Path

from playwright.async_api import Page

from app.exceptions import ScreenshotError
from app.models.domain import Evidence


async def capture_evidence(page: Page, *, evidence_dir: Path, execution_id: str) -> Evidence:
    """Tira um screenshot full-page da consulta, salva em disco e retorna a Evidence (com Base64).

    Valida que o arquivo foi realmente escrito, nao esta vazio, e que o Base64
    gerado pode ser decodificado de volta para os mesmos bytes da imagem.
    """
    await asyncio.to_thread(evidence_dir.mkdir, parents=True, exist_ok=True)
    captured_at = datetime.now(UTC)
    file_name = f"{execution_id}_{captured_at.strftime('%Y%m%dT%H%M%SZ')}.png"
    file_path = evidence_dir / file_name

    try:
        png_bytes = await page.screenshot(path=str(file_path), full_page=True, type="png")
    except Exception as exc:  # noqa: BLE001
        raise ScreenshotError(
            f"Falha ao capturar screenshot da pagina: {exc}",
            user_message="Falha ao capturar a evidencia (screenshot) da consulta.",
        ) from exc

    if not file_path.exists() or file_path.stat().st_size == 0:
        raise ScreenshotError(
            f"Screenshot nao foi salvo corretamente em {file_path}",
            user_message="Falha ao salvar a evidencia (screenshot) da consulta.",
        )

    encoded = base64.b64encode(png_bytes).decode("ascii")
    try:
        decoded_back = base64.b64decode(encoded, validate=True)
    except binascii.Error as exc:
        raise ScreenshotError(f"Base64 gerado e invalido: {exc}") from exc

    if decoded_back != png_bytes:
        raise ScreenshotError("Round-trip Base64 nao corresponde aos bytes originais da imagem.")

    width, height = _read_png_dimensions(png_bytes)

    return Evidence(
        file_path=str(file_path),
        file_name=file_name,
        captured_at=captured_at,
        width=width,
        height=height,
        size_bytes=len(png_bytes),
        base64=encoded,
        mime_type="image/png",
    )


def _read_png_dimensions(png_bytes: bytes) -> tuple[int | None, int | None]:
    """Le largura/altura diretamente do cabecalho IHDR do PNG (sem dependencias externas)."""
    if len(png_bytes) < 24 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return None, None
    width = int.from_bytes(png_bytes[16:20], "big")
    height = int.from_bytes(png_bytes[20:24], "big")
    return width, height
