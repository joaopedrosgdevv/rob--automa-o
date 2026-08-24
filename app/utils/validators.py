"""Validacoes de entrada: CPF, NIS e nome, aplicadas antes de abrir o navegador."""

from __future__ import annotations

import re

from app.exceptions import InvalidInputError

_DIGITS_ONLY = re.compile(r"\D+")


def only_digits(value: str) -> str:
    return _DIGITS_ONLY.sub("", value or "")


def _has_all_same_digit(digits: str) -> bool:
    return len(set(digits)) == 1


def _cpf_check_digits(cpf: str) -> str:
    """Calcula os dois digitos verificadores de um CPF a partir dos 9 primeiros digitos."""
    digits = [int(d) for d in cpf]

    def _digit(seq: list[int], weight_start: int) -> int:
        total = sum(d * w for d, w in zip(seq, range(weight_start, 1, -1), strict=True))
        remainder = (total * 10) % 11
        return 0 if remainder == 10 else remainder

    d1 = _digit(digits[:9], 10)
    d2 = _digit(digits[:9] + [d1], 11)
    return f"{d1}{d2}"


def is_valid_cpf(value: str) -> bool:
    """Valida um CPF pelo algoritmo oficial dos digitos verificadores (modulo 11)."""
    digits = only_digits(value)
    if len(digits) != 11 or _has_all_same_digit(digits):
        return False
    return digits[9:] == _cpf_check_digits(digits[:9])


def is_valid_nis(value: str) -> bool:
    """Valida um NIS/PIS/PASEP pelo algoritmo de digito verificador (modulo 11, pesos 3..9)."""
    digits = only_digits(value)
    if len(digits) != 11 or _has_all_same_digit(digits):
        return False
    weights = [3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    total = sum(int(d) * w for d, w in zip(digits[:10], weights, strict=True))
    remainder = total % 11
    check_digit = 0 if remainder < 2 else 11 - remainder
    return digits[10] == str(check_digit)


def format_cpf(digits: str) -> str:
    d = only_digits(digits)
    if len(d) != 11:
        return digits
    return f"{d[0:3]}.{d[3:6]}.{d[6:9]}-{d[9:11]}"


def validate_name(name: str) -> str:
    cleaned = (name or "").strip()
    if len(cleaned) < 3:
        raise InvalidInputError(
            "Nome deve ter ao menos 3 caracteres.",
            user_message="Parametro 'nome' invalido: informe ao menos 3 caracteres.",
        )
    if not re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ' .-]+", cleaned):
        raise InvalidInputError(
            f"Nome contem caracteres invalidos: {cleaned!r}",
            user_message="Parametro 'nome' invalido: utilize apenas letras e espacos.",
        )
    return cleaned


def validate_cpf(value: str) -> str:
    digits = only_digits(value)
    if len(digits) != 11:
        raise InvalidInputError(
            f"CPF com tamanho invalido: {digits!r}",
            user_message="Parametro 'cpf' invalido: deve conter 11 digitos.",
        )
    if not is_valid_cpf(digits):
        raise InvalidInputError(
            f"CPF com digitos verificadores invalidos: {digits!r}",
            user_message="Parametro 'cpf' invalido: digitos verificadores nao conferem.",
        )
    return digits


def validate_nis(value: str) -> str:
    digits = only_digits(value)
    if len(digits) != 11:
        raise InvalidInputError(
            f"NIS com tamanho invalido: {digits!r}",
            user_message="Parametro 'nis' invalido: deve conter 11 digitos.",
        )
    if not is_valid_nis(digits):
        raise InvalidInputError(
            f"NIS com digito verificador invalido: {digits!r}",
            user_message="Parametro 'nis' invalido: digito verificador nao confere.",
        )
    return digits
