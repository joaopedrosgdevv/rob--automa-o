import pytest

from app.exceptions import InvalidInputError
from app.utils.validators import (
    format_cpf,
    is_valid_cpf,
    is_valid_nis,
    only_digits,
    validate_cpf,
    validate_name,
    validate_nis,
)

VALID_CPF = "11144477735"
VALID_NIS = "12345678900"


def test_only_digits_strips_non_numeric_chars() -> None:
    assert only_digits("111.444.777-35") == VALID_CPF


@pytest.mark.parametrize(
    "cpf",
    ["11144477735", "111.444.777-35"],
)
def test_is_valid_cpf_accepts_known_valid_cpf(cpf: str) -> None:
    assert is_valid_cpf(cpf) is True


@pytest.mark.parametrize(
    "cpf",
    ["11111111111", "12345678900", "111.444.777-30", "123", ""],
)
def test_is_valid_cpf_rejects_invalid_cpf(cpf: str) -> None:
    assert is_valid_cpf(cpf) is False


def test_format_cpf_applies_mask() -> None:
    assert format_cpf(VALID_CPF) == "111.444.777-35"


def test_validate_cpf_returns_digits_for_valid_cpf() -> None:
    assert validate_cpf("111.444.777-35") == VALID_CPF


def test_validate_cpf_raises_for_wrong_length() -> None:
    with pytest.raises(InvalidInputError) as exc_info:
        validate_cpf("123")
    assert "11 digitos" in exc_info.value.user_message


def test_validate_cpf_raises_for_bad_check_digit() -> None:
    with pytest.raises(InvalidInputError, match="digitos verificadores"):
        validate_cpf("11144477736")


def test_is_valid_nis_accepts_known_valid_nis() -> None:
    assert is_valid_nis(VALID_NIS) is True


@pytest.mark.parametrize("nis", ["11111111111", "12345678901", "abc"])
def test_is_valid_nis_rejects_invalid_nis(nis: str) -> None:
    assert is_valid_nis(nis) is False


def test_validate_nis_raises_for_bad_check_digit() -> None:
    with pytest.raises(InvalidInputError, match="digito verificador"):
        validate_nis("12345678909")


def test_validate_name_accepts_full_name() -> None:
    assert validate_name("  Fulano de Tal  ") == "Fulano de Tal"


def test_validate_name_rejects_too_short() -> None:
    with pytest.raises(InvalidInputError, match="3 caracteres"):
        validate_name("Al")


def test_validate_name_rejects_digits() -> None:
    with pytest.raises(InvalidInputError) as exc_info:
        validate_name("Fulano123")
    assert "letras e espacos" in exc_info.value.user_message
