import base64
import struct
import zlib

import pytest

from app.exceptions import ScreenshotError
from app.utils.evidence import _read_png_dimensions, capture_evidence


def _make_png_bytes(width: int, height: int) -> bytes:
    """Monta um PNG 1x1 minimo, valido, mas reportando `width`/`height` no IHDR."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_row = b"\x00" + b"\xff\x00\x00"
    idat = zlib.compress(raw_row)
    return signature + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def test_read_png_dimensions_parses_ihdr() -> None:
    png = _make_png_bytes(1440, 900)
    assert _read_png_dimensions(png) == (1440, 900)


def test_read_png_dimensions_returns_none_for_invalid_png() -> None:
    assert _read_png_dimensions(b"not a png") == (None, None)


def test_base64_round_trip_matches_original_bytes() -> None:
    png = _make_png_bytes(10, 10)
    encoded = base64.b64encode(png).decode("ascii")
    decoded = base64.b64decode(encoded)
    assert decoded == png


class _FakePage:
    def __init__(self, png_bytes: bytes, *, raise_on_screenshot: bool = False) -> None:
        self._png_bytes = png_bytes
        self._raise = raise_on_screenshot
        self.screenshot_calls: list[dict] = []

    async def screenshot(self, *, path: str, full_page: bool, type: str):  # noqa: A002
        self.screenshot_calls.append({"path": path, "full_page": full_page, "type": type})
        if self._raise:
            raise RuntimeError("boom")
        with open(path, "wb") as fh:  # noqa: ASYNC230 (fake de teste, arquivo pequeno)
            fh.write(self._png_bytes)
        return self._png_bytes


@pytest.mark.asyncio
async def test_capture_evidence_writes_file_and_valid_base64(tmp_path) -> None:
    png = _make_png_bytes(800, 600)
    page = _FakePage(png)

    evidence = await capture_evidence(page, evidence_dir=tmp_path, execution_id="exec-123")

    saved_file = tmp_path / evidence.file_name
    assert saved_file.exists()
    assert saved_file.stat().st_size == len(png)
    assert evidence.size_bytes == len(png)
    assert evidence.width == 800
    assert evidence.height == 600
    assert base64.b64decode(evidence.base64) == png


@pytest.mark.asyncio
async def test_capture_evidence_raises_screenshot_error_on_failure(tmp_path) -> None:
    page = _FakePage(b"", raise_on_screenshot=True)

    with pytest.raises(ScreenshotError):
        await capture_evidence(page, evidence_dir=tmp_path, execution_id="exec-err")
