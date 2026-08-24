from pathlib import Path

from app.scraper.waf import is_waf_challenge_html

FIXTURES = Path(__file__).parents[1] / "fixtures"


def test_detects_real_captured_waf_challenge_page() -> None:
    html = (FIXTURES / "waf_challenge.html").read_text(encoding="utf-8")
    assert is_waf_challenge_html(html) is True


def test_detects_real_captured_panorama_page_as_not_challenge() -> None:
    html = (FIXTURES / "panorama_sem_beneficio.html").read_text(encoding="utf-8")
    assert is_waf_challenge_html(html) is False


def test_plain_html_is_not_a_challenge() -> None:
    assert is_waf_challenge_html("<html><body>Consulta de Pessoa Fisica</body></html>") is False
