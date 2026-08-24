import json
from datetime import UTC, datetime
from pathlib import Path

from app.config.settings import PROJECT_ROOT, Settings
from app.models.domain import QueryInfo, QueryResult, QueryStatus, SearchType
from app.services.google_integration import export_result_to_json_file, is_configured


def _settings(tmp_path: Path, *, with_credentials: bool) -> Settings:
    credentials_file = tmp_path / "client_secret.json"
    if with_credentials:
        credentials_file.write_text("{}", encoding="utf-8")
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        google_oauth_client_secret_file=credentials_file,
    )


def _sample_result() -> QueryResult:
    now = datetime.now(UTC)
    return QueryResult(
        status=QueryStatus.SUCCESS,
        query=QueryInfo(
            execution_id="abc123",
            search_type=SearchType.NOME,
            search_value="Fulano",
            social_program_filter=False,
            started_at=now,
            finished_at=now,
            duration_ms=10,
        ),
    )


def test_is_configured_false_when_client_secret_missing(tmp_path: Path) -> None:
    settings = _settings(tmp_path, with_credentials=False)
    assert is_configured(settings) is False


def test_is_configured_true_when_client_secret_present(tmp_path: Path) -> None:
    settings = _settings(tmp_path, with_credentials=True)
    assert is_configured(settings) is True


def test_relative_client_secret_path_resolves_against_project_root() -> None:
    """Regressao: um caminho relativo (o padrao vindo do .env.example) precisa
    resolver a partir da raiz do projeto, nao do diretorio de trabalho atual
    de quem chamou o script - senao `is_configured` erra dependendo de onde
    o comando foi executado.
    """
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        google_oauth_client_secret_file=Path("credentials/client_secret.json"),
    )
    resolved = settings.resolved_google_oauth_client_secret_file()
    assert resolved.is_absolute()
    assert resolved == PROJECT_ROOT / "credentials" / "client_secret.json"


def test_export_result_to_json_file_uses_identifier_datetime_naming(tmp_path: Path) -> None:
    result = _sample_result()
    directory = tmp_path / "data"

    file_path = export_result_to_json_file(result, directory=directory, identifier="abc123")

    assert file_path.exists()
    assert file_path.name.startswith("abc123_")
    assert file_path.suffix == ".json"

    saved = json.loads(file_path.read_text(encoding="utf-8"))
    assert saved["query"]["execution_id"] == "abc123"
    assert saved["status"] == "success"
